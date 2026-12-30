# ROULETTE // STEAM

<img width="1920" height="1032" alt="image" src="https://github.com/user-attachments/assets/e830d760-3f5b-4fa0-ac3e-3255223685c2" />
<img width="1920" height="1032" alt="image" src="https://github.com/user-attachments/assets/1d37ba2c-39b6-45d3-a1a0-a7d414816318" />
<img width="1920" height="1032" alt="image" src="https://github.com/user-attachments/assets/c405dce5-55f9-4ace-bf5c-d9ea96916b3c" />


Lanzador aleatorio estilo apertura de caja para **Steam** y juegos **No-Steam** agregados a Steam, separado en dos categorías (**Historia** y **Sin historia**).

## Opción 1: Arranque rápido (doble clic)
Da doble clic en `iniciar.bat`. La primera vez crea un entorno virtual `.venv`, instala `pywebview` y `vdf`, y abre la aplicación sin ventana de consola.

## Opción 2: Correr desde VS Code
1. Abre la carpeta `steam_roulette` en VS Code (`Archivo > Abrir carpeta...`).
2. En la terminal integrada ejecuta una sola vez:
   ```bash
   pip install -r requirements.txt
   ```
   *(O ejecuta primero `iniciar.bat` para que cree `.venv` automáticamente y luego selecciona `.venv` como intérprete en VS Code).*
3. Presiona `F5` (ya incluye `.vscode/launch.json`).

## Opción 3: Correr desde Visual Studio
1. Abre Visual Studio y elige **Abrir una carpeta local** sobre `steam_roulette`.
2. Si tienes la carga de trabajo de Python, instala `requirements.txt` en tu entorno o ejecuta `iniciar.bat` primero y corre `app.py` con el intérprete de `.venv`.

## Uso rápido
- **Clasificar juegos**: Etiqueta tus títulos en **Historia**, **Sin historia** o **Ignorar** (útil para ocultar herramientas como *Wallpaper Engine*). Todo se guarda en `categorias.json`.
- **Carátulas personalizadas**: Usa el botón **Carpeta covers/** dentro del panel de clasificación (instrucciones dentro de `covers/LEEME.txt`).
- **Atajos**: `Espacio` para girar la ruleta, `Esc` para cerrar la ventana de clasificación o el resultado.
- **Turbo**: Reduce el giro de ~5.7 s a 1.5 s.
