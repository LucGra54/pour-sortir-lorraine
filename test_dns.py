import socket

try:
    ip = socket.gethostbyname("nominatim.openstreetmap.org")
    print("Résolution OK :", ip)
except Exception as e:
    print("ERREUR de résolution :", e)
