from gpiozero import Buzzer
from time import sleep

buzzer = Buzzer(22)

print("BUZZER ON - 10 secondes")
buzzer.on()

sleep(10)

buzzer.off()
print("BUZZER OFF")

