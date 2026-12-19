
from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306
from luma.core.render import canvas
from PIL import ImageFont
import time

# Initialisation de l'écran OLED
serial = i2c(port=1, address=0x3C)
device = ssd1306(serial, width=128, height=64)

print("Test de l'écran OLED démarré")

try:
    while True:
        with canvas(device) as draw:
            draw.text((5, 2), "MAINTENANCE IA", fill="white")
            draw.line((0, 16, 127, 16), fill="white")

            draw.text((5, 23), "Raspberry Pi 5", fill="white")
            draw.text((5, 38), "Ecran OLED OK", fill="white")
            draw.text((5, 52), "Test en cours...", fill="white")

        time.sleep(1)

except KeyboardInterrupt:
    device.clear()
    print("Test termine")
