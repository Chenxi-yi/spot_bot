from fastapi import FastAPI

app = FastAPI()

@app.get("/")
def health():
    return {"status": "ok", "env": "okx_spot_bot"}
