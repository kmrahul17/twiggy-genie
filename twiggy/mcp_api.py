import os
from contextvars import ContextVar
from typing import Annotated, Literal
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from .core import Commerce, Diet, RuleError

uid_context=ContextVar("twiggy_user")
Quantity=Annotated[int, Field(ge=0,le=50)]
Money=Annotated[int,Field(ge=1,le=100_000)]
Eta=Annotated[int,Field(ge=1,le=240)]
Rating=Annotated[float,Field(ge=0,le=5)]
Short=Annotated[str,Field(max_length=120)]
Allergens=Annotated[list[Annotated[str,Field(max_length=35)]],Field(max_length=15)]

class Dish(BaseModel):
    id:str
    restaurant_id:str
    name:str
    veg_type:Literal["veg","egg","nonveg"]
    jain_friendly:bool
    spice_level:int
    allergens:list[str]
    price:int
    prep_minutes:int
    rating:float
    eta_minutes:int

class Restaurant(BaseModel):
    id:str
    name:str
    city:str
    cuisine:str
    rating:float
    open_hours:str
    is_open:bool
    price_band:int

class RestaurantMatch(Restaurant):
    matches:list[Dish]
    min_price:int
    min_eta_minutes:int

class SearchResult(BaseModel):
    restaurants:list[RestaurantMatch]
    city:str
    total_matches:int

class MenuResult(BaseModel):
    restaurant:Restaurant
    dishes:list[Dish]

class CartLine(Dish):
    quantity:int
    line_total:int

class Policy(BaseModel):
    diet:Diet
    allergens:list[str]
    budget:int

class Cart(BaseModel):
    items:list[CartLine]
    total:int
    eta_minutes:int
    currency:Literal["INR"]
    cart_version:int
    budget:int
    restaurant_id:str|None
    policy:Policy

class Preview(Cart):
    confirmation_id:str
    expires_in_seconds:int
    requires_second_confirmation:bool

class OrderResult(BaseModel):
    status:Literal["PLACED","SECOND_CONFIRMATION_REQUIRED"]
    order_id:str|None=None
    total:int
    eta_minutes:int|None=None
    currency:Literal["INR"]

class Tracking(BaseModel):
    order_id:str
    status:str
    progress:list[str]
    cart:Cart
    simulated:bool

class Cancelled(BaseModel):
    order_id:str
    status:Literal["CANCELLED"]

def resolved(call,*args,**kwargs):
    try:
        return call(uid_context.get(),*args,**kwargs)
    except RuleError as e:
        raise ToolError(f"{e.code}: {e.message}") from None

def build_mcp(svc:Commerce):
    # Host validation is independently applied using TWIGGY_ALLOWED_HOSTS in main.py.
    # Only stateless bearer-token clients are used; cookies are not accepted.
    m=FastMCP("Twiggy Genie",instructions="Simulated food ordering. Respect the user's restrictions. Preview and ask for confirmation before placing any order.",
              stateless_http=True,json_response=True,streamable_http_path="/mcp",
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    @m.tool()
    def search_restaurants(query:Short|None=None,cuisine:Short|None=None,city:Short|None=None,
                           diet:Diet|None=None,allergens:Allergens|None=None,max_price:Money|None=None,
                           max_eta_minutes:Eta|None=None,min_rating:Rating|None=None,min_spice:Annotated[int,Field(ge=0,le=5)]|None=None,
                           limit:Annotated[int,Field(ge=1,le=30)]=12,restaurant_id:Short|None=None,
                           restaurant_query:Short|None=None,veg:bool|None=None) -> SearchResult:
        """Search orderable restaurants in the user's city and return matching safe dishes."""
        return SearchResult.model_validate(resolved(svc.search,query=query,cuisine=cuisine,city=city,diet=diet,
            allergens=allergens,max_price=max_price,max_eta_minutes=max_eta_minutes,min_rating=min_rating,
            min_spice=min_spice,limit=limit,restaurant_id=restaurant_id,restaurant_query=restaurant_query,veg=veg))

    @m.tool()
    def get_menu(restaurant_id:Short,diet:Diet|None=None,allergens:Allergens|None=None,max_price:Money|None=None,
                 max_eta_minutes:Eta|None=None)->MenuResult:
        """Read a restaurant by its original dataset ID, with safety-filtered menu and ETA."""
        return MenuResult.model_validate(resolved(svc.menu,restaurant_id,diet,allergens,max_price,max_eta_minutes))

    @m.tool()
    def add_to_cart(dish_id:Short,quantity:Quantity=1,mode:Literal["add","set","replace"]="add",
                    budget:Money|None=None,diet:Diet|None=None,allergens:Allergens|None=None,
                    replace_dish_id:Short|None=None,restaurant_id:Short|None=None,
                    max_eta_minutes:Eta|None=None)->Cart:
        """Add a dish, set its quantity (zero removes), or replace a dish atomically."""
        return Cart.model_validate(resolved(svc.add,dish_id,quantity,mode,budget,diet,allergens,
                                             replace_dish_id,restaurant_id,max_eta_minutes))

    @m.tool()
    def view_cart()->Cart:
        """View only the authenticated user's current cart."""
        return Cart.model_validate(resolved(svc.view))

    @m.tool()
    def preview_order()->Preview:
        """Preview final cart and generate a short-lived ID. Show the preview to the user and ask before placing."""
        return Preview.model_validate(resolved(svc.preview))

    @m.tool()
    def place_order(confirmation_id:Short,confirm_high_value:bool=False)->OrderResult:
        """Place one simulated order after user approval. Above ₹2,000 requires a separate second approval."""
        return OrderResult.model_validate(resolved(svc.place,confirmation_id,confirm_high_value))

    @m.tool()
    def track_order(order_id:Short)->Tracking:
        """Track a user's own simulated order by ID."""
        return Tracking.model_validate(resolved(svc.track,order_id))

    @m.tool()
    def cancel_order(order_id:Short)->Cancelled:
        """Cancel a user's own order before it is out for delivery."""
        return Cancelled.model_validate(resolved(svc.cancel,order_id))
    return m

class MCPBearer:
    def __init__(self,app,store):
        self.app,self.store=app,store

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["path"].rstrip("/")!="/mcp":
            return await self.app(scope,receive,send)
        headers=dict(scope["headers"])
        # Reject browser cross-origin requests. HTTP clients and MCP Inspector may omit Origin.
        allowed=os.getenv("TWIGGY_ALLOWED_ORIGINS","").split(",")
        origin=headers.get(b"origin",b"").decode()
        if origin and origin not in allowed:
            return await JSONResponse({"error":"Origin not allowed"},status_code=403)(scope,receive,send)
        kind,_,token=headers.get(b"authorization",b"").decode("latin-1").partition(" ")
        try:
            if kind.lower()!="bearer":
                raise RuleError("UNAUTHORIZED","A bearer token is required.")
            uid=self.store.identify(token)
        except RuleError:
            return await JSONResponse({"error":"A valid bearer token is required."},status_code=401,
                                      headers={"WWW-Authenticate":"Bearer"})(scope,receive,send)
        reset=uid_context.set(uid)
        try:
            await self.app(scope,receive,send)
        finally:
            uid_context.reset(reset)
