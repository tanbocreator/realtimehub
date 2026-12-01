from fastapi import FastAPI

app = FastAPI(title="Realtimehub Day 2")


@app.get("/hello")
def hello():
    return {"message": "hello, realtimehub!", "day": 2}
