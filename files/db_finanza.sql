-- =====================================================================
-- SISTEMA DE CUENTA CORRIENTE Y CREDITO DIRECTO ("FIADO") MULTI-TIENDA
-- Motor objetivo principal: PostgreSQL 13+
-- Notas de portabilidad a MySQL 8+ al final del archivo.
-- Metodo financiero: Frances Vencido | Base 30/360
-- Redondeo: montos 2 decimales | tasas 7 decimales
-- =====================================================================

-- =====================================================================
-- 1. MAESTROS
-- =====================================================================

-- Roles del sistema: SUPERADMIN (plataforma), DUENIO (tienda), CLIENTE
CREATE TABLE roles (
    id          SMALLSERIAL PRIMARY KEY,
    codigo      VARCHAR(20) NOT NULL UNIQUE
                CHECK (codigo IN ('SUPERADMIN','DUENIO','CLIENTE')),
    nombre      VARCHAR(50) NOT NULL
);

-- Monedas soportadas por la plataforma
CREATE TABLE monedas (
    codigo      CHAR(3) PRIMARY KEY,           -- ISO 4217, ej: PEN, USD
    nombre      VARCHAR(30) NOT NULL,
    simbolo     VARCHAR(5)  NOT NULL
);

-- =====================================================================
-- 2. TIENDAS (MULTI-TENANT)
-- =====================================================================

CREATE TABLE tiendas (
    id              BIGSERIAL PRIMARY KEY,
    nombre          VARCHAR(150) NOT NULL,
    tipo_negocio    VARCHAR(50),                -- bodega, bazar, peluqueria, etc.
    numero_documento VARCHAR(30),                -- RUC/NIT/RFC
    direccion       VARCHAR(255),
    telefono        VARCHAR(30),
    moneda_default  CHAR(3) NOT NULL REFERENCES monedas(codigo) ON DELETE RESTRICT,
    estado          VARCHAR(20) NOT NULL DEFAULT 'ACTIVO'
                    CHECK (estado IN ('ACTIVO','INACTIVO','SUSPENDIDO')),
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- =====================================================================
-- 3. USUARIOS, CREDENCIALES Y AUDITORIA
-- =====================================================================

-- tienda_id = NULL unicamente para usuarios con rol SUPERADMIN.
-- Regla de negocio (aplicar en capa de aplicacion o trigger):
--   SUPERADMIN  -> tienda_id IS NULL
--   DUENIO/CLIENTE -> tienda_id IS NOT NULL
CREATE TABLE usuarios (
    id                  BIGSERIAL PRIMARY KEY,
    tienda_id           BIGINT NULL REFERENCES tiendas(id) ON DELETE CASCADE,
    rol_id              SMALLINT NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    nombres             VARCHAR(100) NOT NULL,
    apellidos           VARCHAR(100),
    email               VARCHAR(150) NOT NULL UNIQUE,
    password_hash       VARCHAR(255) NOT NULL,
    salt                VARCHAR(100),
    estado              VARCHAR(20) NOT NULL DEFAULT 'ACTIVO'
                        CHECK (estado IN ('ACTIVO','INACTIVO','BLOQUEADO')),
    intentos_fallidos   SMALLINT NOT NULL DEFAULT 0,
    ultimo_login        TIMESTAMP,
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE auditoria_logs (
    id              BIGSERIAL PRIMARY KEY,
    usuario_id      BIGINT NULL REFERENCES usuarios(id) ON DELETE SET NULL,
    tienda_id       BIGINT NULL REFERENCES tiendas(id) ON DELETE SET NULL,
    accion          VARCHAR(50) NOT NULL,   -- LOGIN, LOGIN_FAILED, CREATE, UPDATE, DELETE, PAGO_REGISTRADO...
    entidad         VARCHAR(50) NOT NULL,   -- nombre de tabla afectada
    entidad_id      BIGINT,
    detalle         TEXT,                   -- JSON con estado antes/despues
    ip_address      VARCHAR(45),
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- =====================================================================
-- 4. CLIENTES Y CONFIGURACION DE CREDITO
-- =====================================================================

CREATE TABLE clientes (
    id                  BIGSERIAL PRIMARY KEY,
    tienda_id           BIGINT NOT NULL REFERENCES tiendas(id) ON DELETE CASCADE,
    usuario_id          BIGINT NULL REFERENCES usuarios(id) ON DELETE SET NULL,
    nombres             VARCHAR(100) NOT NULL,
    apellidos           VARCHAR(100) NOT NULL,
    tipo_documento      VARCHAR(20),
    numero_documento    VARCHAR(30),
    telefono            VARCHAR(30),
    direccion           VARCHAR(255),
    estado              VARCHAR(20) NOT NULL DEFAULT 'ACTIVO'
                        CHECK (estado IN ('ACTIVO','INACTIVO','MOROSO','BLOQUEADO')),
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tienda_id, numero_documento)
);

-- Historico versionado: cada cambio de condiciones crea una nueva fila.
-- Solo una fila por cliente puede tener activo = TRUE (ver indice unico parcial mas abajo).
-- Las ventas guardan un "snapshot" (FK directa) a la config vigente al momento de la compra,
-- de modo que cambios futuros en la tasa NO alteran calculos ya realizados.
CREATE TABLE configuraciones_credito (
    id                      BIGSERIAL PRIMARY KEY,
    cliente_id              BIGINT NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
    moneda                  CHAR(3) NOT NULL REFERENCES monedas(codigo) ON DELETE RESTRICT,
    tasa_interes            DECIMAL(18,7) NOT NULL CHECK (tasa_interes >= 0),
    tipo_tasa_interes       VARCHAR(10) NOT NULL CHECK (tipo_tasa_interes IN ('NOMINAL','EFECTIVA')),
    periodo_capitalizacion  VARCHAR(15) CHECK (periodo_capitalizacion IN
                            ('MENSUAL','BIMESTRAL','TRIMESTRAL','SEMESTRAL','ANUAL')),
    tasa_moratoria          DECIMAL(18,7) NOT NULL CHECK (tasa_moratoria >= 0),
    tipo_tasa_moratoria     VARCHAR(10) NOT NULL CHECK (tipo_tasa_moratoria IN ('NOMINAL','EFECTIVA')),
    limite_credito          DECIMAL(12,2) NOT NULL CHECK (limite_credito > 0),
    max_meses_credito       SMALLINT NOT NULL CHECK (max_meses_credito >= 1),
    dia_corte               SMALLINT NOT NULL CHECK (dia_corte BETWEEN 1 AND 31),
    dia_pago                SMALLINT NOT NULL CHECK (dia_pago BETWEEN 1 AND 31),
    vigente_desde           DATE NOT NULL,
    vigente_hasta           DATE,               -- NULL = vigente actual
    activo                  BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_vigencia_config CHECK (vigente_hasta IS NULL OR vigente_hasta >= vigente_desde),
    -- Solo aplica capitalizacion si la tasa es NOMINAL
    CONSTRAINT chk_periodo_capitalizacion CHECK (
        (tipo_tasa_interes = 'NOMINAL' AND periodo_capitalizacion IS NOT NULL) OR
        (tipo_tasa_interes = 'EFECTIVA')
    )
);

-- Garantiza una unica configuracion ACTIVA por cliente (PostgreSQL: indice parcial)
CREATE UNIQUE INDEX ux_config_credito_activa
    ON configuraciones_credito (cliente_id)
    WHERE activo = TRUE;

-- =====================================================================
-- 5. CATALOGO DE PRODUCTOS/SERVICIOS (SIN INVENTARIO)
-- =====================================================================

CREATE TABLE proveedores (
    id          BIGSERIAL PRIMARY KEY,
    tienda_id   BIGINT NOT NULL REFERENCES tiendas(id) ON DELETE CASCADE,
    nombre      VARCHAR(150) NOT NULL,
    contacto    VARCHAR(100),
    telefono    VARCHAR(30),
    email       VARCHAR(150),
    estado      VARCHAR(20) NOT NULL DEFAULT 'ACTIVO' CHECK (estado IN ('ACTIVO','INACTIVO')),
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE productos (
    id                      BIGSERIAL PRIMARY KEY,
    tienda_id               BIGINT NOT NULL REFERENCES tiendas(id) ON DELETE CASCADE,
    proveedor_id            BIGINT NULL REFERENCES proveedores(id) ON DELETE SET NULL,
    nombre                  VARCHAR(150) NOT NULL,
    marca                   VARCHAR(100),
    descripcion             TEXT,
    unidad_medida           VARCHAR(20) NOT NULL DEFAULT 'UNIDAD',
    url_imagen              VARCHAR(500),
    precio_contado          DECIMAL(12,2) NOT NULL CHECK (precio_contado > 0),
    precio_lista_credito    DECIMAL(12,2) NOT NULL CHECK (precio_lista_credito > 0),
    tipo_venta_permitida    VARCHAR(15) NOT NULL DEFAULT 'AMBOS'
                            CHECK (tipo_venta_permitida IN ('CONTADO','CREDITO','AMBOS')),
    tipo_credito_permitido  VARCHAR(15) NOT NULL DEFAULT 'AMBOS'
                            CHECK (tipo_credito_permitido IN ('FIN_MES','CUOTAS','AMBOS')),
    estado                  VARCHAR(20) NOT NULL DEFAULT 'ACTIVO' CHECK (estado IN ('ACTIVO','INACTIVO')),
    created_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_precio_credito_mayor CHECK (precio_lista_credito >= precio_contado)
);

-- =====================================================================
-- 6. VENTAS (COMPRAS A CREDITO / CONTADO)
-- =====================================================================

-- config_credito_id: snapshot de la configuracion vigente al momento de la venta.
-- fecha_corte_aplicable: fecha de corte del ciclo mensual donde cae la compra.
-- Validaciones de linea de credito y max_meses_credito se hacen en la capa de
-- aplicacion (o via trigger BEFORE INSERT) contra configuraciones_credito.
CREATE TABLE ventas (
    id                          BIGSERIAL PRIMARY KEY,
    tienda_id                   BIGINT NOT NULL REFERENCES tiendas(id) ON DELETE RESTRICT,
    cliente_id                  BIGINT NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,
    config_credito_id           BIGINT NOT NULL REFERENCES configuraciones_credito(id) ON DELETE RESTRICT,
    usuario_registro_id         BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    fecha_hora                  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    tipo_pago                   VARCHAR(15) NOT NULL CHECK (tipo_pago IN ('FIN_MES','CUOTAS')),
    num_cuotas                  SMALLINT NOT NULL DEFAULT 1 CHECK (num_cuotas >= 1),
    moneda                      CHAR(3) NOT NULL REFERENCES monedas(codigo) ON DELETE RESTRICT,
    monto_total                 DECIMAL(12,2) NOT NULL CHECK (monto_total > 0),
    fecha_corte_aplicable       DATE NOT NULL,
    fecha_primer_vencimiento    DATE NOT NULL,
    dias_gracia_primer_periodo  SMALLINT CHECK (dias_gracia_primer_periodo >= 0),
    estado                      VARCHAR(15) NOT NULL DEFAULT 'PENDIENTE'
                                CHECK (estado IN ('PENDIENTE','PARCIAL','PAGADA','MORA','ANULADA')),
    created_at                  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_tipo_pago_cuotas CHECK (tipo_pago = 'CUOTAS' OR num_cuotas = 1)
);

CREATE TABLE venta_detalle (
    id              BIGSERIAL PRIMARY KEY,
    venta_id        BIGINT NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    producto_id     BIGINT NOT NULL REFERENCES productos(id) ON DELETE RESTRICT,
    cantidad        DECIMAL(10,2) NOT NULL CHECK (cantidad > 0),
    precio_unitario DECIMAL(12,2) NOT NULL CHECK (precio_unitario > 0),
    subtotal        DECIMAL(12,2) NOT NULL CHECK (subtotal > 0)
);

-- =====================================================================
-- 7. CRONOGRAMA DE PAGOS (METODO FRANCES VENCIDO, BASE 30/360)
-- =====================================================================

CREATE TABLE cronograma_cuotas (
    id                      BIGSERIAL PRIMARY KEY,
    venta_id                BIGINT NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    num_cuota               SMALLINT NOT NULL CHECK (num_cuota >= 1),
    fecha_vencimiento        DATE NOT NULL,
    dias_periodo             SMALLINT NOT NULL CHECK (dias_periodo > 0),  -- 30 en meses regulares
    saldo_capital_inicial    DECIMAL(12,2) NOT NULL CHECK (saldo_capital_inicial >= 0),
    cuota_capital            DECIMAL(12,2) NOT NULL CHECK (cuota_capital >= 0),
    cuota_interes            DECIMAL(12,2) NOT NULL CHECK (cuota_interes >= 0),
    cuota_total              DECIMAL(12,2) NOT NULL CHECK (cuota_total >= 0),
    saldo_capital_final      DECIMAL(12,2) NOT NULL CHECK (saldo_capital_final >= 0),
    monto_pagado             DECIMAL(12,2) NOT NULL DEFAULT 0 CHECK (monto_pagado >= 0),
    estado                   VARCHAR(15) NOT NULL DEFAULT 'PENDIENTE'
                             CHECK (estado IN ('PENDIENTE','PARCIAL','PAGADA','MORA')),
    UNIQUE (venta_id, num_cuota)
);

-- =====================================================================
-- 8. MORA (INTERES MORATORIO)
-- =====================================================================

-- Referencia polimorfica controlada: aplica a una VENTA completa (pago fin de mes)
-- o a una CUOTA especifica (venta en cuotas).
CREATE TABLE moras (
    id                              BIGSERIAL PRIMARY KEY,
    tipo_referencia                 VARCHAR(10) NOT NULL CHECK (tipo_referencia IN ('VENTA','CUOTA')),
    venta_id                        BIGINT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    cuota_id                        BIGINT NULL REFERENCES cronograma_cuotas(id) ON DELETE CASCADE,
    cliente_id                      BIGINT NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
    fecha_inicio_mora               DATE NOT NULL,
    fecha_calculo                   DATE NOT NULL,
    dias_mora                       INT NOT NULL CHECK (dias_mora >= 0),
    saldo_capital_vencido           DECIMAL(12,2) NOT NULL CHECK (saldo_capital_vencido >= 0),
    tasa_moratoria_aplicada         DECIMAL(18,7) NOT NULL CHECK (tasa_moratoria_aplicada >= 0),
    interes_moratorio_calculado     DECIMAL(12,2) NOT NULL CHECK (interes_moratorio_calculado >= 0),
    interes_moratorio_pagado        DECIMAL(12,2) NOT NULL DEFAULT 0 CHECK (interes_moratorio_pagado >= 0),
    estado                          VARCHAR(15) NOT NULL DEFAULT 'PENDIENTE'
                                    CHECK (estado IN ('PENDIENTE','PARCIAL','PAGADA')),
    created_at                      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_mora_referencia CHECK (
        (tipo_referencia = 'VENTA' AND venta_id IS NOT NULL AND cuota_id IS NULL) OR
        (tipo_referencia = 'CUOTA' AND cuota_id IS NOT NULL AND venta_id IS NULL)
    )
);

-- =====================================================================
-- 9. ESTADO DE CUENTA (GENERADO EN FECHA DE CORTE)
-- =====================================================================

CREATE TABLE estados_cuenta (
    id                      BIGSERIAL PRIMARY KEY,
    tienda_id               BIGINT NOT NULL REFERENCES tiendas(id) ON DELETE CASCADE,
    cliente_id              BIGINT NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
    fecha_corte             DATE NOT NULL,
    fecha_pago_pactada      DATE NOT NULL,
    saldo_anterior          DECIMAL(12,2) NOT NULL DEFAULT 0,
    cargos_nuevos           DECIMAL(12,2) NOT NULL DEFAULT 0,
    interes_compensatorio   DECIMAL(12,2) NOT NULL DEFAULT 0,
    interes_moratorio       DECIMAL(12,2) NOT NULL DEFAULT 0,
    total_a_pagar           DECIMAL(12,2) NOT NULL DEFAULT 0,
    estado                  VARCHAR(15) NOT NULL DEFAULT 'GENERADO'
                            CHECK (estado IN ('GENERADO','PAGADO','PARCIAL','VENCIDO')),
    created_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (cliente_id, fecha_corte)
);

CREATE TABLE estado_cuenta_detalle (
    id                  BIGSERIAL PRIMARY KEY,
    estado_cuenta_id    BIGINT NOT NULL REFERENCES estados_cuenta(id) ON DELETE CASCADE,
    tipo_item           VARCHAR(15) NOT NULL
                        CHECK (tipo_item IN ('COMPRA','CUOTA','INTERES_COMP','MORA')),
    venta_id            BIGINT NULL REFERENCES ventas(id) ON DELETE SET NULL,
    cuota_id            BIGINT NULL REFERENCES cronograma_cuotas(id) ON DELETE SET NULL,
    mora_id             BIGINT NULL REFERENCES moras(id) ON DELETE SET NULL,
    descripcion         VARCHAR(255),
    monto               DECIMAL(12,2) NOT NULL CHECK (monto >= 0)
);

-- =====================================================================
-- 10. PAGOS E IMPUTACION (PRELACION: 1 MORA, 2 INTERES COMP., 3 CAPITAL)
-- =====================================================================

CREATE TABLE pagos (
    id                      BIGSERIAL PRIMARY KEY,
    tienda_id               BIGINT NOT NULL REFERENCES tiendas(id) ON DELETE RESTRICT,
    cliente_id              BIGINT NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,
    usuario_registro_id     BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    fecha_hora              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    monto_pagado            DECIMAL(12,2) NOT NULL CHECK (monto_pagado > 0),
    moneda                  CHAR(3) NOT NULL REFERENCES monedas(codigo) ON DELETE RESTRICT,
    metodo_pago             VARCHAR(30) NOT NULL DEFAULT 'EFECTIVO'
                            CHECK (metodo_pago IN ('EFECTIVO','TRANSFERENCIA','TARJETA','YAPE','PLIN','OTRO')),
    referencia               VARCHAR(100),
    created_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Cada fila = una porcion del pago aplicada a un concepto especifico,
-- respetando el orden de prelacion 1=Mora, 2=Interes compensatorio, 3=Capital.
CREATE TABLE pago_aplicaciones (
    id                  BIGSERIAL PRIMARY KEY,
    pago_id             BIGINT NOT NULL REFERENCES pagos(id) ON DELETE CASCADE,
    orden_prelacion     SMALLINT NOT NULL CHECK (orden_prelacion IN (1,2,3)),
    tipo_aplicacion     VARCHAR(20) NOT NULL
                        CHECK (tipo_aplicacion IN ('MORA','INTERES_COMPENSATORIO','CAPITAL')),
    mora_id             BIGINT NULL REFERENCES moras(id) ON DELETE SET NULL,
    cuota_id            BIGINT NULL REFERENCES cronograma_cuotas(id) ON DELETE SET NULL,
    venta_id            BIGINT NULL REFERENCES ventas(id) ON DELETE SET NULL,
    monto_aplicado      DECIMAL(12,2) NOT NULL CHECK (monto_aplicado > 0),
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_orden_prelacion_tipo CHECK (
        (orden_prelacion = 1 AND tipo_aplicacion = 'MORA' AND mora_id IS NOT NULL) OR
        (orden_prelacion = 2 AND tipo_aplicacion = 'INTERES_COMPENSATORIO') OR
        (orden_prelacion = 3 AND tipo_aplicacion = 'CAPITAL')
    )
);

-- =====================================================================
-- 11. INDICES PARA OPTIMIZAR EL ESTADO DE CUENTA EN FECHA DE CORTE
-- =====================================================================

-- Busqueda de todas las ventas de un cliente que caen en un ciclo de corte
CREATE INDEX ix_ventas_cliente_corte ON ventas (cliente_id, fecha_corte_aplicable);
CREATE INDEX ix_ventas_tienda_fecha  ON ventas (tienda_id, fecha_hora);
CREATE INDEX ix_ventas_estado        ON ventas (estado);

-- Cuotas por vencer / vencidas, clave para generar el estado de cuenta
CREATE INDEX ix_cuotas_venta         ON cronograma_cuotas (venta_id);
CREATE INDEX ix_cuotas_fecha_venc    ON cronograma_cuotas (fecha_vencimiento, estado);

-- Mora activa por cliente
CREATE INDEX ix_moras_cliente_estado ON moras (cliente_id, estado);
CREATE INDEX ix_moras_venta          ON moras (venta_id);
CREATE INDEX ix_moras_cuota          ON moras (cuota_id);

-- Estado de cuenta: lectura rapida por cliente + fecha de corte (ya cubierta por UNIQUE)
CREATE INDEX ix_estcta_tienda_corte  ON estados_cuenta (tienda_id, fecha_corte);
CREATE INDEX ix_estcta_detalle_ec    ON estado_cuenta_detalle (estado_cuenta_id);

-- Pagos e imputaciones, para reconstruir aplicacion de prelacion
CREATE INDEX ix_pagos_cliente_fecha  ON pagos (cliente_id, fecha_hora);
CREATE INDEX ix_pagoaplic_pago       ON pago_aplicaciones (pago_id);
CREATE INDEX ix_pagoaplic_cuota      ON pago_aplicaciones (cuota_id);
CREATE INDEX ix_pagoaplic_mora       ON pago_aplicaciones (mora_id);

-- Configuracion de credito vigente por cliente (busqueda O(1) del activo)
CREATE INDEX ix_configcred_cliente_activo ON configuraciones_credito (cliente_id, activo);

-- Catalogo por tienda
CREATE INDEX ix_productos_tienda_estado ON productos (tienda_id, estado);
CREATE INDEX ix_clientes_tienda_estado  ON clientes (tienda_id, estado);

-- Auditoria: consultas por usuario/tienda y rango de fechas
CREATE INDEX ix_auditoria_tienda_fecha ON auditoria_logs (tienda_id, created_at);
CREATE INDEX ix_auditoria_usuario      ON auditoria_logs (usuario_id, created_at);

-- =====================================================================
-- 12. DATOS MAESTROS INICIALES (SEED)
-- =====================================================================

INSERT INTO roles (codigo, nombre) VALUES
    ('SUPERADMIN', 'Administrador del Sistema'),
    ('DUENIO',     'Administrador de Tienda'),
    ('CLIENTE',    'Cliente de Tienda');

INSERT INTO monedas (codigo, nombre, simbolo) VALUES
    ('PEN', 'Sol Peruano',      'S/'),
    ('USD', 'Dolar Americano',  '$');

-- =====================================================================
-- NOTAS DE PORTABILIDAD A MySQL 8+
-- =====================================================================
-- 1. Reemplazar BIGSERIAL / SMALLSERIAL por BIGINT AUTO_INCREMENT / SMALLINT AUTO_INCREMENT.
-- 2. Agregar ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 al final de cada CREATE TABLE.
-- 3. MySQL no soporta indices unicos parciales (WHERE activo = TRUE).
--    Alternativa: columna generada STORED que sea NULL cuando activo=FALSE y
--    UNIQUE sobre (cliente_id, columna_generada), o forzar la regla via TRIGGER.
-- 4. MySQL 8.0.16+ ya soporta CHECK CONSTRAINT con la misma sintaxis usada aqui.
-- 5. TIMESTAMP en MySQL tiene rango limitado (hasta 2038); considerar DATETIME
--    si se requiere mayor rango.
-- =====================================================================