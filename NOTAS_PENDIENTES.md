# Pendientes conocidos

- [ ] La tienda "Bodega de Prueba" (RUC 20123456789) fue creada manualmente vía Django
  shell/admin como atajo temporal para poder probar el signup y las ventas mientras se
  construye la Fase 3 (gestión de tiendas dentro de la aplicación).
- [ ] FALTA construir: pantalla de administración de tiendas accesible desde la app
  (rol ADMIN_SISTEMA), con alta/baja, tal como pide el enunciado del curso, punto 1.
  No basta con /admin/ de Django para la entrega final.
- [ ] El usuario admin@example.com quedó vinculado como Cliente.usuario del cliente de
  prueba "Cliente DePrueba" (solo para poder probar /ventas/mi-cuenta/). Antes de la
  entrega final, crear un usuario cliente de prueba separado y desvincular al admin, para
  no mezclar el rol de administrador de sistema con el de cliente en los datos de prueba.

## Completado
- [x] Capitalización de período de gracia (Parte A) — validada end-to-end
- [x] Mora automática + Estado de Cuenta (Parte B) — validada end-to-end, sin doble conteo
- [x] Implementado ProductoUpdateView y ProductoDeleteView con soft delete (activo=False)
- [x] Agregado URLs y templates para edición y eliminación de productos
- [x] Corregido ClienteDeleteView para usar soft delete en lugar de hard delete (resuelve ProtectedError)
- [x] Verificado funcionamiento completo de ambas funcionalidades con scripts de prueba
- [x] Limpiado archivos de backup y prueba temporales