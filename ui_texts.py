"""
ui_texts.py
===========
Textos de ayuda en lenguaje sencillo para la interfaz (ajustes de visión, vista de bordes y comandos).
Separados de gui.py para poder editarlos sin tocar código de ventanas.
"""

# Cada ajuste: atributo de DetectorConfig, título, rango, qué hace en palabras simples.
AJUSTES = [
    {"clave": "canny_low", "titulo": "Sensibilidad a bordes débiles", "min": 0, "max": 255,
     "texto": "Qué tan tenue puede ser un borde para que cuente. Bájalo si el programa no encuentra los "
              "bordes de tu hoja (poco contraste entre la hoja y la mesa)."},
    {"clave": "canny_high", "titulo": "Exigencia para bordes seguros", "min": 0, "max": 255,
     "texto": "Qué tan marcado debe ser un borde para tomarlo por seguro. Súbelo si aparecen bordes falsos "
              "(vetas de la mesa, sombras, texto de la hoja)."},
    {"clave": "min_area_pct", "titulo": "Tamaño mínimo de la hoja (%)", "min": 1, "max": 90,
     "texto": "Cuánto de la imagen debe ocupar la hoja. Súbelo para ignorar objetos pequeños; bájalo si la hoja "
              "se ve lejos o pequeña."},
    {"clave": "blur_kernel", "titulo": "Suavizado de la imagen", "min": 1, "max": 15,
     "texto": "Difumina un poco la imagen antes de buscar bordes. Más suavizado = menos ruido y textura, pero "
              "bordes menos precisos."},
    {"clave": "dilate_iterations", "titulo": "Engrosar bordes", "min": 0, "max": 5,
     "texto": "Hace más gruesos los bordes para cerrar huecos y que el contorno de la hoja quede completo. "
              "Súbelo si el contorno aparece cortado."},
]

# Combinaciones listas para usar (valores de AJUSTES).
PRESETS = {
    "Normal": {"canny_low": 50, "canny_high": 150, "min_area_pct": 8, "blur_kernel": 5, "dilate_iterations": 2},
    "Poco contraste": {"canny_low": 30, "canny_high": 90, "min_area_pct": 8, "blur_kernel": 5, "dilate_iterations": 3},
    "Mesa con textura": {"canny_low": 80, "canny_high": 200, "min_area_pct": 12, "blur_kernel": 9, "dilate_iterations": 2},
    "Hoja lejos": {"canny_low": 40, "canny_high": 120, "min_area_pct": 3, "blur_kernel": 5, "dilate_iterations": 2},
}

AJUSTES_INTRO = ("La detección ya viene calibrada: normalmente NO necesitas tocar nada aquí. Si el programa no "
                 "encuentra tu hoja, prueba primero uno de los perfiles de abajo. Los controles finos están "
                 "ocultos por defecto.")

BORDES_AYUDA = ("¿Qué es la vista «Bordes»?\n"
                "Es lo que «ve» el programa antes de buscar la hoja: una imagen en blanco y negro donde las líneas "
                "blancas son los contornos que encontró (bordes de la hoja, objetos, sombras).\n"
                "Si tu hoja no se detecta, actívala: el contorno de la hoja debería verse como un rectángulo "
                "cerrado. Si está cortado, sube «Engrosar bordes» o baja la sensibilidad. Es solo para diagnóstico; "
                "desactivada no gasta recursos.")

COMANDOS_EJEMPLO = ('Prueba: "crear carpeta calculos" · "captura uno" · "mover a calculos" · '
                    '"transcribir captura 1 en pdf" · "ver papelera" · "donde estoy"')
