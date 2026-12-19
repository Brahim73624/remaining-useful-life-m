
import time
from smbus2 import SMBus

ADDR = 0x68

# Conversion identique à la collecte
ACC = 8192.0 / 9.81
GYR = 65.5

bus = SMBus(1)

# Configuration du MPU6050
bus.write_byte_data(ADDR, 0x6B, 0x00)  # Réveil
time.sleep(0.1)

bus.write_byte_data(ADDR, 0x1A, 0x01)  # Filtre passe-bas
bus.write_byte_data(ADDR, 0x19, 0x01)  # Échantillonnage
bus.write_byte_data(ADDR, 0x1C, 0x08)  # Accéléromètre ±4 g
bus.write_byte_data(ADDR, 0x1B, 0x08)  # Gyroscope ±500 °/s

time.sleep(0.1)

def convertir(h, l):
    valeur = (h << 8) | l
    return valeur - 65536 if valeur >= 32768 else valeur

try:
    for i in range(10):
        d = bus.read_i2c_block_data(ADDR, 0x3B, 14)

        ax = convertir(d[0], d[1]) / ACC
        ay = convertir(d[2], d[3]) / ACC
        az = convertir(d[4], d[5]) / ACC

        gx = convertir(d[8], d[9]) / GYR
        gy = convertir(d[10], d[11]) / GYR
        gz = convertir(d[12], d[13]) / GYR

        print(
            f"Acc: {ax:.2f}, {ay:.2f}, {az:.2f} | "
            f"Gyro: {gx:.2f}, {gy:.2f}, {gz:.2f}"
        )

        time.sleep(0.2)

finally:
    bus.close()

