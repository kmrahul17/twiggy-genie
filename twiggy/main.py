import asyncio
from collections import defaultdict,deque
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import time
from typing import Annotated,Literal

from fastapi import Depends,FastAPI,Request,Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse,JSONResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent import run_turn
from .core import Commerce,Diet,Profile,RuleError
from .mcp_api import build_mcp,MCPBearer

svc=Commerce()
mcp=build_mcp(svc)
mcp_app=mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield

app=FastAPI(title="Twiggy Genie", version="0.1.0",lifespan=lifespan)
app.add_middleware(MCPBearer,store=svc.store)
allowed=[s.strip() for s in os.getenv("TWIGGY_ALLOWED_HOSTS","localhost,127.0.0.1,testserver").split(",") if s.strip()]
render_host=os.getenv("RENDER_EXTERNAL_HOSTNAME")
if render_host and render_host not in allowed:
    allowed.append(render_host)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=allowed)
WEB=Path(__file__).resolve().parents[1]/"web"
app.mount("/assets",StaticFiles(directory=WEB),name="assets")
recent=defaultdict(deque)
# Bounded striped locks serialize concurrent turns from a user in this single-worker build.
turn_locks=[asyncio.Lock() for _ in range(64)]

class Credentials(BaseModel):
    email:str=Field(min_length=3,max_length=254)
    password:str=Field(min_length=8,max_length=128)

class Signup(Credentials):
    profile:Profile

class Search(BaseModel):
    query:str|None=Field(default=None,max_length=120)
    cuisine:str|None=Field(default=None,max_length=120)
    city:str|None=Field(default=None,max_length=40)
    diet:Diet|None=None
    allergens:list[str]|None=Field(default=None,max_length=15)
    max_price:int|None=Field(default=None,ge=1,le=100000)
    max_eta_minutes:int|None=Field(default=None,ge=1,le=240)
    min_rating:float|None=Field(default=None,ge=0,le=5)
    min_spice:int|None=Field(default=None,ge=0,le=5)
    limit:int=Field(default=12,ge=1,le=30)

class CartChange(BaseModel):
    dish_id:str=Field(max_length=120)
    quantity:int=Field(default=1,ge=0,le=50)
    mode:Literal["add","set","replace"]="add"
    budget:int|None=Field(default=None,ge=1,le=100000)
    diet:Diet|None=None
    allergens:list[str]|None=Field(default=None,max_length=15)
    replace_dish_id:str|None=Field(default=None,max_length=120)
    max_eta_minutes:int|None=Field(default=None,ge=1,le=240)

class Place(BaseModel):
    confirmation_id:str=Field(max_length=120)
    confirm_high_value:bool=False

class Chat(BaseModel):
    message:str=Field(min_length=1,max_length=1500)

def bearer(r:Request):
    kind,_,token=r.headers.get("authorization","").partition(" ")
    uid=svc.store.identify(token if kind.lower()=="bearer" else None)
    return uid,token

User=Annotated[tuple[str,str],Depends(bearer)]

def throttle(req,bucket,limit):
    # In-memory per-process demonstration rate limits. In production put
    # distributed rate limits at the trusted hosting edge.
    now=time.monotonic()
    if len(recent)>4096:
        for k in [k for k,q in recent.items() if q and now-q[-1]>60]:
            recent.pop(k,None)
        if len(recent)>4096 and (bucket,req.client.host if req.client else "") not in recent:
            raise RuleError("RATE_LIMITED","Try again in a minute.")
    q=recent[(bucket,req.client.host if req.client else "")]
    while q and q[0]<=now-60: q.popleft()
    if len(q)>=limit: raise RuleError("RATE_LIMITED","Try again in a minute.")
    q.append(now)

@app.middleware("http")
async def response_headers(req,call_next):
    response=await call_next(req)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Content-Security-Policy"]="default-src 'self'; frame-ancestors 'none'; style-src 'self'; script-src 'self'; connect-src 'self'"
    if req.url.path.startswith("/api/"): response.headers["Cache-Control"]="no-store"
    return response

@app.exception_handler(RuleError)
def rule_error(req,err):
    status={"UNAUTHORIZED":401,"NOT_FOUND":404,"RATE_LIMITED":429,"ACCOUNT_EXISTS":409,
            "INVALID_CONFIRMATION":409,"CONFIRMATION_REQUIRED":409,"EVAL_DISABLED":403}.get(err.code,400)
    return JSONResponse({"code":err.code,"detail":err.message,**err.details},status_code=status)

@app.exception_handler(RequestValidationError)
def invalid(req,err):
    # Do not log or echo request payloads, especially passwords.
    return JSONResponse({"code":"INVALID_INPUT","detail":"Check the required fields and allowed values.",
                         "fields":[list(e["loc"]) for e in err.errors()]},status_code=422)

@app.get("/")
def index():
    return FileResponse(WEB/"index.html")

@app.get("/health")
def health():
    return {"status":"ok","catalogue":{"restaurants":len(svc.restaurants),"dishes":len(svc.dishes)},
            "llm_configured":bool(os.getenv("GROQ_API_KEY")),"simulation":True}

@app.post("/api/auth/signup",status_code=201)
def signup(data:Signup,req:Request):
    throttle(req,"signup",12)
    email=data.email.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email):
        raise RuleError("INVALID_EMAIL","Enter a valid email address.")
    return {"token":svc.store.create(data.profile,email,data.password)}

@app.post("/api/auth/login")
def login(data:Credentials,req:Request):
    throttle(req,"login",15)
    return {"token":svc.store.login(data.email.strip().casefold(),data.password)}

@app.post("/api/eval/token")
def eval_token(data:Profile,req:Request):
    if os.getenv("TWIGGY_ENABLE_EVAL","true").lower()!="true":
        raise RuleError("EVAL_DISABLED","The evaluation endpoint is disabled.")
    throttle(req,"eval",120)
    return {"token":svc.store.create(data)}

@app.get("/api/profile")
def profile(user:User):
    return svc.store.get_profile(user[0])

@app.put("/api/profile")
def update_profile(data:Profile,user:User):
    svc.store.set_profile(user[0],data)
    return data

@app.post("/api/restaurants/search")
def search(data:Search,user:User):
    return svc.search(user[0],**data.model_dump())

@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id:str,user:User):
    return svc.menu(user[0],restaurant_id)

@app.get("/api/cart")
def cart(user:User):
    return svc.view(user[0])

@app.post("/api/cart/items")
def edit_cart(data:CartChange,user:User):
    return svc.add(user[0],**data.model_dump())

@app.post("/api/orders/preview")
def preview(user:User):
    return svc.preview(user[0])

@app.post("/api/orders")
def place(data:Place,user:User):
    return svc.place(user[0],**data.model_dump())

@app.get("/api/orders/{order_id}")
def track(order_id:str,user:User):
    return svc.track(user[0],order_id)

@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id:str,user:User):
    return svc.cancel(user[0],order_id)

@app.get("/api/orders/{order_id}/stream")
async def track_stream(order_id:str,user:User,req:Request):
    uid=user[0]
    first=svc.track(uid,order_id)  # authenticate ownership before opening the stream
    async def events():
        previous=None
        current=first
        for _ in range(48):  # bounded; client can re-open after a transient interruption
            if await req.is_disconnected(): break
            status=current["status"]
            if status!=previous:
                payload={"order_id":order_id,"status":status,"progress":current["progress"]}
                yield "event: status\ndata: "+json.dumps(payload)+"\n\n"
                previous=status
            else:
                yield ": heartbeat\n\n"
            if status in ("DELIVERED","CANCELLED"): break
            await asyncio.sleep(2)
            current=svc.track(uid,order_id)
    return StreamingResponse(events(),media_type="text/event-stream",headers={"X-Accel-Buffering":"no"})

@app.post("/api/chat")
async def chat(data:Chat,user:User,req:Request):
    throttle(req,"chat",180)
    uid,token=user
    async def eventstream():
        queue=asyncio.Queue()
        async def emit(kind,payload):
            await queue.put((kind,payload))
        async def execute():
            try:
                async with turn_locks[hash(uid)%len(turn_locks)]:
                    result=await run_turn(data.message,uid,token,svc.store,emit)
                await emit("result",result.public())
            except Exception:
                await emit("error",{"message":"The ordering service is unavailable. Check the cart before retrying."})
            finally:
                await queue.put(None)
        job=asyncio.create_task(execute())
        try:
            while True:
                record=await queue.get()
                if record is None: break
                kind,payload=record
                yield f"event: {kind}\ndata: {json.dumps(payload,ensure_ascii=False)}\n\n"
        finally:
            # If a user disconnects, cancel any outstanding operation; placement remains atomic in SQLite.
            if not job.done():
                job.cancel()
                await asyncio.gather(job,return_exceptions=True)
    return StreamingResponse(eventstream(),media_type="text/event-stream",
                             headers={"X-Accel-Buffering":"no","Cache-Control":"no-store"})

app.mount("/",mcp_app)
