import os
import uvicorn

if __name__=="__main__":
    uvicorn.run("twiggy.main:app",host=os.getenv("TWIGGY_BIND","127.0.0.1"),
                port=int(os.getenv("PORT","8000")),workers=1)
