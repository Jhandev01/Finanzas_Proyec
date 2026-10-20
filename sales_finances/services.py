"""Servicios de lógica de negocio para ventas y finanzas."""
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum, F, ExpressionWrapper, DecimalField
from django.utils import timezone

from .models import Cliente, Tienda, Venta, CronogramaCuota, Mora, EstadoCuenta, EstadoCuentaDetalle
from .utils_finance import calcular_interes_moratorio, calcular_interes_compensatorio, redondear_monto, proxima_fecha_con_dia


def generar_corte(tienda=None, fecha_corte=None):
    """
    Genera el corte de mora y estado de cuenta para una tienda o todas las tiendas.

    Args:
        tienda (Tienda, optional): Si se proporciona, solo procesa esta tienda.
                                   Si es None, procesa todas las tiendas activas.
        fecha_corte (date, optional): Fecha de corte para el proceso.
                                      Si es None, se usa la fecha actual.

    Returns:
        dict: Resumen con contadores de moras creadas/actualizadas y estados de cuenta generados.
    """
    if fecha_corte is None:
        fecha_corte = timezone.localdate()

    # Determinar qué tiendas procesar
    if tienda is None:
        tiendas = Tienda.objects.filter(activo=True)
    else:
        tiendas = [tienda]

    moras_creadas = 0
    moras_actualizadas = 0
    estados_creados = 0
    estados_actualizados = 0

    with transaction.atomic():
        for tienda_obj in tiendas:
            # Clientes activos de la tienda
            clientes = Cliente.objects.filter(tienda=tienda_obj, activo=True)

            for cliente in clientes:
                # 1. Procesar cuotas vencidas y crear/actualizar moras
                cuotas_vencidas = CronogramaCuota.objects.filter(
                    venta__cliente=cliente,
                    venta__tienda=tienda_obj,
                    estado__in=['PENDIENTE', 'PARCIAL'],
                    fecha_vencimiento__lt=fecha_corte
                ).select_related('venta')

                for cuota in cuotas_vencidas:
                    dias_mora = (fecha_corte - cuota.fecha_vencimiento).days
                    monto_vencido = cuota.cuota_total - cuota.monto_pagado
                    if monto_vencido <= 0:
                        continue  # Ya pagada completamente

                    interes_moratorio = calcular_interes_moratorio(
                        monto_vencido,
                        cuota.venta.tasa_moratoria_pactada,
                        cuota.venta.tipo_tasa_moratoria_pactada,
                        dias_mora,
                        cuota.venta.capitalizacion_pactada,
                    )

                    # Buscar si ya existe una mora para esta cuota
                    mora_existente = Mora.objects.filter(cuota=cuota).first()
                    if mora_existente:
                        # Actualizar solo ciertos campos, preservando interes_moratorio_pagado y estado
                        mora_existente.fecha_inicio_mora = cuota.fecha_vencimiento
                        mora_existente.fecha_calculo = fecha_corte
                        mora_existente.dias_mora = dias_mora
                        mora_existente.saldo_capital_vencido = monto_vencido  # Precisión 1: monto total pendiente
                        mora_existente.tasa_moratoria_aplicada = cuota.venta.tasa_moratoria_pactada
                        mora_existente.interes_moratorio_calculado = interes_moratorio
                        # Si el nuevo interés calculado es menor o igual a lo ya pagado, marcar como pagada
                        if mora_existente.interes_moratorio_calculado <= mora_existente.interes_moratorio_pagado:
                            mora_existente.estado = "PAGADA"
                        else:
                            # Mantener el estado existente (a menos que estuviera pagada y ahora tenga más interés, pero eso no debería pasar)
                            # Si estaba pagada y ahora tiene más interés, entonces debería estar pendiente o parcial
                            if mora_existente.estado == "PAGADA":
                                # Re-evaluar el estado basado en lo pagado vs lo calculado
                                if mora_existente.interes_moratorio_pagado < mora_existente.interes_moratorio_calculado:
                                    mora_existente.estado = "PARCIAL" if mora_existente.interes_moratorio_pagado > 0 else "PENDIENTE"
                                # Si lo pagado cubre todo el interés, entonces está pagada
                                else:
                                    mora_existente.estado = "PAGADA"
                        mora_existente.save()
                        moras_actualizadas += 1
                    else:
                        # Crear nueva mora
                        mora = Mora.objects.create(
                            cliente=cliente,
                            cuota=cuota,
                            fecha_inicio_mora=cuota.fecha_vencimiento,
                            fecha_calculo=fecha_corte,
                            dias_mora=dias_mora,
                            saldo_capital_vencido=monto_vencido,  # Precisión 1: monto total pendiente
                            tasa_moratoria_aplicada=cuota.venta.tasa_moratoria_pactada,
                            interes_moratorio_calculado=interes_moratorio,
                            interes_moratorio_pagado=0,
                            estado="PENDIENTE",
                        )
                        moras_creadas += 1

                    # Marcar la cuota como en mora (si no está pagada)
                    if cuota.estado != 'PAGADA':
                        cuota.estado = 'MORA'
                        cuota.save(update_fields=['estado'])

                # 2. Generar o actualizar EstadoCuenta para el cliente si tiene deuda activa
                # Verificar si el cliente tiene al menos una mora activa o una cuota pendiente
                moras_activas = Mora.objects.filter(cliente=cliente).exclude(estado='PAGADA').exists()
                cuotas_pendientes = CronogramaCuota.objects.filter(
                    venta__cliente=cliente,
                    venta__tienda=tienda_obj
                ).exclude(estado='PAGADA').exists()
                ventas_fin_mes_pendientes = Venta.objects.filter(
                    cliente=cliente,
                    tipo_pago='FIN_MES'
                ).exclude(estado__in=['PAGADA', 'ANULADA']).exists()

                if not (moras_activas or cuotas_pendientes or ventas_fin_mes_pendientes):
                    continue  # No hay deuda activa, no generar estado de cuenta

                # Calcular campos para EstadoCuenta
                # Interés moratorio total (suma de intereses de moras activas)
                interes_moratorio_total = Mora.objects.filter(
                    cliente=cliente
                ).exclude(estado='PAGADA').aggregate(
                    total=Sum('interes_moratorio_calculado')
                )['total'] or Decimal('0')

                # Capital pendiente total (suma de saldos de cuotas no pagadas)
                capital_pendiente_total = CronogramaCuota.objects.filter(
                    venta__cliente=cliente,
                    venta__tienda=tienda_obj
                ).exclude(estado='PAGADA').aggregate(
                    total=Sum(ExpressionWrapper(F('cuota_total') - F('monto_pagado'), output_field=DecimalField()))
                )['total'] or Decimal('0')

                # --- FIX: incluir monto_total de ventas FIN_MES pendientes como capital pendiente ---
                capital_pendiente_fin_mes = Venta.objects.filter(
                    cliente=cliente,
                    tipo_pago='FIN_MES'
                ).exclude(estado__in=['PAGADA', 'ANULADA']).aggregate(
                    total=Sum('monto_total')
                )['total'] or Decimal('0')
                capital_pendiente_total += capital_pendiente_fin_mes

                # Interés compensatorio pendiente:
                #   Solo para ventas FIN_MES pendientes: interés sobre el monto total desde la fecha de la venta hasta el corte
                interes_compensatorio_total = Decimal('0')

                # Desde ventas FIN_MES pendientes
                ventas_fin_mes_para_interes = Venta.objects.filter(
                    cliente=cliente,
                    tipo_pago='FIN_MES'
                ).exclude(estado__in=['PAGADA', 'ANULADA'])
                for venta in ventas_fin_mes_para_interes:
                    # Calcular días desde la fecha de la venta hasta la fecha de corte
                    dias_transcurridos = (fecha_corte - venta.fecha_hora.date()).days
                    if dias_transcurridos > 0:
                        interes = calcular_interes_compensatorio(
                            venta.monto_total,
                            venta.tasa_interes_pactada,
                            venta.tipo_tasa_interes_pactada,
                            dias_transcurridos,
                            venta.capitalizacion_pactada,
                        )
                        interes_compensatorio_total += interes

                total_a_pagar = interes_moratorio_total + interes_compensatorio_total + capital_pendiente_total

                # Fecha de pago pactada (próxima fecha de pago después del corte)
                # Usamos la función reutilizable proxima_fecha_con_dia
                fecha_pago_pactada = proxima_fecha_con_dia(fecha_corte, cliente.dia_pago)

                # Crear o actualizar EstadoCuenta
                estado_cuenta, creada = EstadoCuenta.objects.update_or_create(
                    cliente=cliente,
                    fecha_corte=fecha_corte,
                    defaults={
                        'tienda': tienda_obj,
                        'fecha_pago_pactada': fecha_pago_pactada,
                        'saldo_anterior': Decimal('0'),  # Se podría mejorar con historial
                        'cargos_nuevos': Decimal('0'),
                        'interes_compensatorio': redondear_monto(interes_compensatorio_total),
                        'interes_moratorio': redondear_monto(interes_moratorio_total),
                        'total_a_pagar': redondear_monto(total_a_pagar),
                        'estado': 'GENERADO',
                    }
                )
                if creada:
                    estados_creados += 1
                else:
                    estados_actualizados += 1

                # 3. Crear detalle de EstadoCuenta (detalles)
                # Primero, eliminar detalles existentes para este estado de cuenta (para evitar duplicados al actualizar)
                EstadoCuentaDetalle.objects.filter(estado_cuenta=estado_cuenta).delete()

                # Ítems tipo CUOTA: cada cuota pendiente (ordenadas por fecha de la venta)
                cuotas_para_detalle = CronogramaCuota.objects.filter(
                    venta__cliente=cliente,
                    venta__tienda=tienda_obj
                ).exclude(estado='PAGADA').order_by('venta__fecha_hora', 'num_cuota')

                for cuota in cuotas_para_detalle:
                    # Según enunciado: usar cuota_total (monto total de la cuota, no pendiente)
                    EstadoCuentaDetalle.objects.create(
                        estado_cuenta=estado_cuenta,
                        tipo_item='CUOTA',
                        cuota=cuota,
                        descripcion=f'Cuota {cuota.num_cuota} de venta {cuota.venta_id}',
                        monto=redondear_monto(cuota.cuota_total)
                    )

                # Ítems tipo MORA: cada mora activa (con descripción explícita de interés por mora)
                moras_para_detalle = Mora.objects.filter(
                    cliente=cliente
                ).exclude(estado='PAGADA')

                for mora in moras_para_detalle:
                    EstadoCuentaDetalle.objects.create(
                        estado_cuenta=estado_cuenta,
                        tipo_item='MORA',
                        mora=mora,
                        descripcion='Interés por mora',
                        monto=redondear_monto(mora.interes_moratorio_calculado)
                    )

                # Ítems tipo INTERES_COMP: por cada venta FIN_MES pendiente que tenga interés compensatorio pendiente
                for venta in ventas_fin_mes_para_interes:
                    dias_transcurridos = (fecha_corte - venta.fecha_hora.date()).days
                    if dias_transcurridos > 0:
                        interes = calcular_interes_compensatorio(
                            venta.monto_total,
                            venta.tasa_interes_pactada,
                            venta.tipo_tasa_interes_pactada,
                            dias_transcurridos,
                            venta.capitalizacion_pactada,
                        )
                        if interes > 0:
                            EstadoCuentaDetalle.objects.create(
                                estado_cuenta=estado_cuenta,
                                tipo_item='INTERES_COMP',
                                venta=venta,
                                descripcion=f'Interés compensatorio - Venta {venta.id} (FIN_MES)',
                                monto=redondear_monto(interes)
                            )

    return {
        'moras_creadas': moras_creadas,
        'moras_actualizadas': moras_actualizadas,
        'estados_cuenta_generados': estados_creados + estados_actualizados,
        'estados_cuenta_creados': estados_creados,
        'estados_cuenta_actualizados': estados_actualizados,
    }