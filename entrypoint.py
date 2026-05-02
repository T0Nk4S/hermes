"""
entrypoint.py
Arranca FastAPI (puerto 8000) y Flask (puerto 5000) en threads separados.
El Nginx del contenedor hace proxy de ambos desde el puerto 8084.
"""
import threading
import logging
import os
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)

# Arrancar FastAPI
def start_fastapi():
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, log_level="info", reload=False)

# Arrancar Flask
def start_flask():
    sys.path.insert(0, "/app/ui")
    from ui.app import app
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)

if __name__ == "__main__":
    t1 = threading.Thread(target=start_fastapi, daemon=True)
    t2 = threading.Thread(target=start_flask, daemon=True)

    t1.start()
    t2.start()

    t1.join()
    t2.join()