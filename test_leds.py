
import RPi.GPIO as GPIO
import time

# Configuration des GPIO
LED_VERTE = 17
LED_ROUGE = 27

GPIO.setmode(GPIO.BCM)

GPIO.setup(LED_VERTE, GPIO.OUT)
GPIO.setup(LED_ROUGE, GPIO.OUT)

try:
    debut = time.time()

    while time.time() - debut < 60:

        # LED verte allumée
        GPIO.output(LED_VERTE, GPIO.HIGH)
        GPIO.output(LED_ROUGE, GPIO.LOW)
        print("LED VERTE ALLUMEE")
        time.sleep(2)

        # LED rouge allumée
        GPIO.output(LED_VERTE, GPIO.LOW)
        GPIO.output(LED_ROUGE, GPIO.HIGH)
        print("LED ROUGE ALLUMEE")
        time.sleep(2)

finally:
    GPIO.output(LED_VERTE, GPIO.LOW)
    GPIO.output(LED_ROUGE, GPIO.LOW)
    GPIO.cleanup()
    print("Test termine.")
