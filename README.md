## Configuración

1. Copia `.env.example` a `.env` y rellena tus credenciales
2. Descarga tu `google_creds.json` desde Google Cloud Console
3. Instala dependencias: `pip install -r requirements.txt`

## Uso

```
python garmin_a_sheets.py             # desde la última fecha registrada en Sheets
python garmin_a_sheets.py 2026-01-01  # desde una fecha específica
```

## Sin abrir una terminal (Raycast)

`Registrar-Ejercicios.ps1` es un envoltorio que hace `cd` a esta carpeta y ejecuta
el script por ti, así que puede llamarse desde cualquier lugar:

```
.\Registrar-Ejercicios.ps1
.\Registrar-Ejercicios.ps1 -FechaInicio 2026-01-01
```

Para dispararlo desde Raycast, añade tu carpeta de *Script Commands* de Raycast
(por ejemplo `C:\Users\oscar\dev\raycast-scripts`) en
`Raycast → Extensions → Script Commands → Add Directories`. Ahí vive
`sincronizar-ejercicios-garmin.ps1`, que llama a este envoltorio y muestra el
resultado dentro de Raycast. Luego busca **"Sincronizar Ejercicios a Sheets"**
y, opcionalmente, escribe una fecha de inicio.
