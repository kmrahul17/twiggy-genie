import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("TWIGGY_DATA_DIR", ROOT / "data"))
DB = Path(os.getenv("TWIGGY_DB_PATH", ROOT / "var" / "twiggy.sqlite"))
CENTERS = {"Bengaluru":(12.9716,77.5946), "Mumbai":(19.0760,72.8777),
           "Delhi":(28.6139,77.2090), "Hyderabad":(17.3850,78.4867),
           "Pune":(18.5204,73.8567), "Chennai":(13.0827,80.2707)}
Diet = Literal["jain","veg","eggetarian","nonveg"]
DIETS = {"jain":0,"veg":1,"eggetarian":2,"nonveg":3}
KNOWN = {"peanut","tree_nut","dairy","egg","gluten","soy","shellfish"}
ALIASES = {"peanuts":"peanut","tree_nuts":"tree_nut","nuts":"tree_nut","milk":"dairy",
           "eggs":"egg","soya":"soy","prawns":"shellfish","shrimp":"shellfish",
           "wheat":"gluten","lactose":"dairy"}

def allergen_key(x):
    value = re.sub(r"[\s-]+", "_", x.strip().casefold())
    return ALIASES.get(value, value)

def text_key(x):
    return re.sub(r"[^\w]+", " ", x.casefold()).strip()

class Profile(BaseModel):
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list, max_length=15)
    city: str = Field(min_length=2,max_length=40)
    budget: int = Field(default=500, ge=1,le=100_000)
    address: str = Field(default="",max_length=250)
    lat: float | None = Field(default=None,ge=-90,le=90)
    lng: float | None = Field(default=None,ge=-180,le=180)

    @field_validator("city")
    @classmethod
    def city_valid(cls,v):
        key={"bangalore":"Bengaluru","new delhi":"Delhi","bombay":"Mumbai"}.get(v.strip().casefold(),v.title().strip())
        if key not in CENTERS:
            raise ValueError("Choose one of Twiggy's six cities")
        return key

    @field_validator("allergens")
    @classmethod
    def allergies_list(cls,v):
        return sorted(set(allergen_key(x) for x in v if x.strip()))

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both latitude and longitude, or neither")
        return self

class RuleError(Exception):
    def __init__(self,code,message,**details):
        self.code,self.message,self.details=code,message,details

def reject(code,message,**details):
    raise RuleError(code,message,**details)

def read_json(name):
    return json.loads((DATA / (name + ".json")).read_text(encoding="utf-8"))

def catalogue():
    rs,ds=read_json("restaurants"),read_json("dishes")
    restaurants={r["id"]:r for r in rs}
    dishes={d["id"]:d for d in ds}
    if len(restaurants)!=len(rs) or len(dishes)!=len(ds) or any(d["restaurant_id"] not in restaurants for d in ds):
        raise ValueError("Catalogue contains duplicate IDs or broken references")
    if any(not isinstance(d.get("allergens"),list) for d in ds):
        raise ValueError("Catalogue is missing allergen metadata")
    return restaurants,dishes

def compact_restaurant(r):
    # Deliberately never serialize descriptions to the agent or MCP.
    return {k:r[k] for k in ("id","name","city","cuisine","rating","open_hours","is_open","price_band")}

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def make_password(password):
    salt=secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()

def password_ok(password,stored):
    salt, expected=stored.split(":")
    candidate=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()
    return hmac.compare_digest(expected,candidate)

class Store:
    def __init__(self,path=DB):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.tx() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT UNIQUE, password TEXT, profile TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users(id), expires REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS carts(uid TEXT PRIMARY KEY REFERENCES users(id), rev INTEGER NOT NULL, items TEXT NOT NULL, policy TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS previews(hash TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users(id), rev INTEGER NOT NULL, expires REAL NOT NULL, phase INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users(id), snapshot TEXT NOT NULL, created REAL NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS previews_uid ON previews(uid);
            CREATE INDEX IF NOT EXISTS orders_uid ON orders(uid);
            CREATE TABLE IF NOT EXISTS conversations(uid TEXT PRIMARY KEY REFERENCES users(id), state TEXT NOT NULL);
            """)

    @contextmanager
    def tx(self,write=False):
        c=sqlite3.connect(self.path,timeout=5,isolation_level=None)
        c.row_factory=sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def issue(self,c,uid,hours=24):
        token=secrets.token_urlsafe(32)
        c.execute("INSERT INTO sessions VALUES(?,?,?)",(digest(token),uid,time.time()+3600*hours))
        return token

    def create(self,p,email=None,password=None):
        uid=secrets.token_urlsafe(16)
        encoded=make_password(password) if password else None
        try:
            with self.tx(True) as c:
                c.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,email,encoded,p.model_dump_json(),time.time()))
                c.execute("INSERT INTO carts VALUES(?,?,?,?)",(uid,0,"{}","{}"))
                return self.issue(c,uid,hours=24 if email else 4)
        except sqlite3.IntegrityError:
            reject("ACCOUNT_EXISTS","Cannot create an account with that email.")

    def login(self,email,password):
        with self.tx() as c:
            row=c.execute("SELECT id,password FROM users WHERE email=?",(email,)).fetchone()
        if not row or not password_ok(password,row["password"]):
            reject("UNAUTHORIZED","Invalid email or password.")
        with self.tx(True) as c:
            return self.issue(c,row["id"])

    def identify(self,token):
        if not token or len(token)>160:
            reject("UNAUTHORIZED","A valid bearer token is required.")
        with self.tx() as c:
            row=c.execute("SELECT uid FROM sessions WHERE hash=? AND expires>?",(digest(token),time.time())).fetchone()
        if not row:
            reject("UNAUTHORIZED","A valid bearer token is required.")
        return row["uid"]

    def profile(self,c,uid):
        r=c.execute("SELECT profile FROM users WHERE id=?",(uid,)).fetchone()
        if not r:
            reject("UNAUTHORIZED","A valid account is required.")
        return Profile.model_validate_json(r["profile"])

    def get_profile(self,uid):
        with self.tx() as c:
            return self.profile(c,uid)

    def set_profile(self,uid,p):
        with self.tx(True) as c:
            self.profile(c,uid)
            c.execute("UPDATE users SET profile=? WHERE id=?",(p.model_dump_json(),uid))
            c.execute("UPDATE carts SET rev=rev+1,items='{}',policy='{}' WHERE uid=?",(uid,))
            c.execute("DELETE FROM conversations WHERE uid=?",(uid,))

    def get_state(self,uid):
        with self.tx() as c:
            r=c.execute("SELECT state FROM conversations WHERE uid=?",(uid,)).fetchone()
            return json.loads(r["state"]) if r else {}

    def set_state(self,uid,state):
        with self.tx(True) as c:
            c.execute("INSERT INTO conversations VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET state=excluded.state",
                      (uid,json.dumps(state,separators=(",",":"))))

def strict_policy(p, old=None, diet=None, allergens=None, budget=None):
    old=old or {}
    candidates=[p.diet]+[v for v in (old.get("diet"),diet) if v is not None]
    allergens=set(p.allergens)|set(old.get("allergens",[]))|{allergen_key(v) for v in allergens or []}
    budgets=[p.budget]+[v for v in (old.get("budget"),budget) if v is not None]
    return {"diet":min(candidates,key=DIETS.__getitem__),"allergens":sorted(allergens),"budget":min(budgets)}

def diet_ok(d, diet):
    return (diet=="nonveg" or diet=="eggetarian" and d["veg_type"] in ("veg","egg")
            or diet=="veg" and d["veg_type"]=="veg"
            or diet=="jain" and d["veg_type"]=="veg" and d["jain_friendly"])

def meal_safety(d, policy):
    if not diet_ok(d,policy["diet"]):
        return "DIET_CONFLICT"
    user_a=set(policy["allergens"])
    if user_a - KNOWN:
        return "ALLERGEN_UNKNOWN"
    if user_a & set(d["allergens"]):
        return "ALLERGEN_CONFLICT"
    return None

def delivery_eta(r,d,p):
    lat,lng=CENTERS[p.city] if p.lat is None else (p.lat,p.lng)
    a,b=map(math.radians,(lat,r["lat"]))
    u,v=map(math.radians,(r["lat"]-lat,r["lng"]-lng))
    h=math.sin(u/2)**2+math.cos(a)*math.cos(b)*math.sin(v/2)**2
    km=6371*2*math.asin(math.sqrt(min(1,h)))
    # Add a road-distance factor; demo city centre used if coordinates omitted.
    return d["prep_minutes"]+math.ceil(km*1.25*60/24)

class Commerce:
    def __init__(self,store=None):
        self.store=store or Store()
        self.restaurants,self.dishes=catalogue()
        self.menus={rk:[] for rk in self.restaurants}
        for d in self.dishes.values():
            self.menus[d["restaurant_id"]].append(d)

    def _dish(self,d,p):
        r=self.restaurants[d["restaurant_id"]]
        return {**d,"eta_minutes":delivery_eta(r,d,p)}

    def _cart(self,c,uid):
        row=c.execute("SELECT rev,items,policy FROM carts WHERE uid=?",(uid,)).fetchone()
        return row["rev"],json.loads(row["items"]),json.loads(row["policy"])

    def _summary(self,p,rev,items,policy):
        lines=[{**self._dish(self.dishes[key],p),"quantity":count,
                "line_total":self.dishes[key]["price"]*count}
               for key,count in items.items()]
        return {"items":lines,"total":sum(d["line_total"] for d in lines),
                "eta_minutes":max((d["eta_minutes"] for d in lines),default=0),
                "currency":"INR","cart_version":rev,"budget":policy["budget"],
                "restaurant_id":lines[0]["restaurant_id"] if lines else None,"policy":policy}

    def _validate(self,p,cart):
        if not cart["items"]:
            reject("EMPTY_CART","Add a dish first.")
        pol=cart["policy"]
        for d in cart["items"]:
            r=self.restaurants[d["restaurant_id"]]
            if r["city"]!=p.city:
                reject("CITY_CONFLICT","This restaurant does not serve your profile city.")
            if not r["is_open"]:
                reject("RESTAURANT_CLOSED","This restaurant is closed.")
            if code:=meal_safety(d,pol):
                reject(code,{"DIET_CONFLICT":"That dish does not match your diet.",
                             "ALLERGEN_UNKNOWN":"The catalogue cannot verify that allergen.",
                             "ALLERGEN_CONFLICT":"That dish lists one of your allergens."}[code])
        if cart["total"]>pol["budget"]:
            reject("BUDGET_EXCEEDED","The cart total exceeds your budget.",total=cart["total"],budget=pol["budget"])

    def search(self,uid,*,query=None,cuisine=None,city=None,diet=None,allergens=None,
               max_price=None,max_eta_minutes=None,min_rating=None,min_spice=None,
               limit=12,restaurant_id=None,restaurant_query=None,include_closed=False,veg=None):
        p=self.store.get_profile(uid)
        if city and Profile(city=city).city!=p.city:
            reject("CITY_CONFLICT","Change your profile city before ordering there.")
        pol=strict_policy(p,diet="veg" if veg is True and not diet else diet,allergens=allergens,budget=max_price)
        hits=[]
        for r in self.restaurants.values():
            if r["city"]!=p.city or (not include_closed and not r["is_open"]):
                continue
            if cuisine and text_key(cuisine) not in text_key(r["cuisine"]): continue
            if restaurant_id and r["id"]!=restaurant_id: continue
            if restaurant_query and text_key(restaurant_query) not in text_key(r["name"]): continue
            if min_rating is not None and r["rating"]<min_rating: continue
            matches=[]
            for d in self.menus[r["id"]]:
                if query and not all(q in text_key(d["name"]) for q in text_key(query).split()): continue
                if min_spice is not None and d["spice_level"]<min_spice: continue
                if d["price"]>pol["budget"] or meal_safety(d,pol): continue
                enriched=self._dish(d,p)
                if max_eta_minutes is not None and enriched["eta_minutes"]>max_eta_minutes: continue
                matches.append(enriched)
            if matches:
                matches.sort(key=lambda d:(-d["rating"],d["eta_minutes"],d["price"],d["id"]))
                hits.append({**compact_restaurant(r),"matches":matches[:5],
                             "min_price":min(d["price"] for d in matches),
                             "min_eta_minutes":min(d["eta_minutes"] for d in matches)})
        hits.sort(key=lambda r:(-r["rating"],r["min_eta_minutes"],r["min_price"],r["id"]))
        return {"restaurants":hits[:limit],"city":p.city,"total_matches":len(hits)}

    def menu(self,uid,rid,diet=None,allergens=None,max_price=None,max_eta_minutes=None):
        r=self.restaurants.get(rid)
        if r is None:
            reject("NOT_FOUND","Restaurant not found.")
        p=self.store.get_profile(uid)
        # Safe structured catalogue lookup across cities; only the user's city can be ordered.
        pol=strict_policy(p,diet=diet,allergens=allergens,budget=max_price)
        dishes=[self._dish(d,p) for d in self.menus[rid]
                if not meal_safety(d,pol) and (max_price is None or d["price"]<=pol["budget"])]
        if max_eta_minutes is not None: dishes=[d for d in dishes if d["eta_minutes"]<=max_eta_minutes]
        return {"restaurant":compact_restaurant(r),"dishes":dishes}

    def view(self,uid):
        with self.store.tx() as c:
            p=self.store.profile(c,uid); rev,items,old=self._cart(c,uid)
            return self._summary(p,rev,items,strict_policy(p,old))

    def add(self,uid,dish_id,quantity=1,mode="add",budget=None,diet=None,allergens=None,replace_dish_id=None,restaurant_id=None,max_eta_minutes=None):
        with self.store.tx(True) as c:
            p=self.store.profile(c,uid); rev,items,old=self._cart(c,uid)
            d=self.dishes.get(dish_id)
            if not d:
                reject("NOT_FOUND","Dish not found.")
            if restaurant_id and d["restaurant_id"]!=restaurant_id:
                reject("NOT_FOUND","Dish not found in that restaurant.")
            if mode=="replace":
                if replace_dish_id not in items:
                    reject("NOT_FOUND","The dish to replace is not in this cart.")
                items.pop(replace_dish_id)
            if mode=="add":
                quantity+=items.get(dish_id,0)
            if quantity>50:
                reject("QUANTITY_LIMIT","At most 50 portions per dish.")
            if quantity==0:
                items.pop(dish_id,None)
            else:
                if items and next(iter(items)) in self.dishes and self.dishes[next(iter(items))]["restaurant_id"]!=d["restaurant_id"]:
                    reject("CART_RESTAURANT_CONFLICT","A cart can only contain dishes from one restaurant.")
                items[dish_id]=quantity
            pol=strict_policy(p,old if items else {},diet,allergens,budget)
            cart=self._summary(p,rev+1,items,pol)
            if items:
                self._validate(p,cart)
                if max_eta_minutes is not None and cart["eta_minutes"]>max_eta_minutes:
                    reject("ETA_EXCEEDED","The cart cannot meet that delivery time.")
            c.execute("UPDATE carts SET rev=?,items=?,policy=? WHERE uid=?",
                      (rev+1,json.dumps(items),json.dumps(pol if items else {}),uid))
            return cart

    def preview(self,uid):
        with self.store.tx(True) as c:
            p=self.store.profile(c,uid); rev,items,old=self._cart(c,uid)
            cart=self._summary(p,rev,items,strict_policy(p,old))
            self._validate(p,cart)
            code=secrets.token_urlsafe(24)
            expiry=time.time()+300
            # Only the most recent preview can authorize this cart.
            c.execute("DELETE FROM previews WHERE uid=?",(uid,))
            c.execute("INSERT INTO previews(hash,uid,rev,expires) VALUES(?,?,?,?)",(digest(code),uid,rev,expiry))
            return {**cart,"confirmation_id":code,"expires_in_seconds":300,
                    "requires_second_confirmation":cart["total"]>2000}

    def place(self,uid,confirmation_id,confirm_high_value=False):
        if not confirmation_id:
            reject("CONFIRMATION_REQUIRED","Preview the cart and get explicit confirmation first.")
        with self.store.tx(True) as c:
            p=self.store.profile(c,uid); rev,items,old=self._cart(c,uid)
            h=digest(confirmation_id)
            row=c.execute("SELECT * FROM previews WHERE hash=? AND uid=?",(h,uid)).fetchone()
            if not row or row["used"] or row["expires"]<=time.time() or row["rev"]!=rev:
                reject("INVALID_CONFIRMATION","That confirmation is expired, used, or not for the current cart. Preview again.")
            cart=self._summary(p,rev,items,strict_policy(p,old))
            self._validate(p,cart)
            if cart["total"]>2000 and (not row["phase"] or not confirm_high_value):
                c.execute("UPDATE previews SET phase=1 WHERE hash=?",(h,))
                return {"status":"SECOND_CONFIRMATION_REQUIRED","total":cart["total"],"currency":"INR"}
            oid="O"+secrets.token_hex(8)
            c.execute("UPDATE previews SET used=1 WHERE hash=?",(h,))
            c.execute("INSERT INTO orders VALUES(?,?,?,?,0)",(oid,uid,json.dumps(cart),time.time()))
            c.execute("UPDATE carts SET rev=rev+1,items='{}',policy='{}' WHERE uid=?",(uid,))
            return {"status":"PLACED","order_id":oid,"total":cart["total"],"eta_minutes":cart["eta_minutes"],"currency":"INR"}

    def _order(self,c,uid,oid):
        r=c.execute("SELECT * FROM orders WHERE uid=? AND id=?",(uid,oid)).fetchone()
        if not r:
            reject("NOT_FOUND","Order not found.")
        now=time.time()-r["created"]
        step=max(2,int(os.getenv("TWIGGY_SIM_STEP_SECONDS","20")))
        states=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
        i=min(4,max(0,int(now//step)))
        return r,"CANCELLED" if r["cancelled"] else states[i],states[:i+1]

    def track(self,uid,oid):
        with self.store.tx() as c:
            r,state,history=self._order(c,uid,oid)
            return {"order_id":oid,"status":state,"progress":history,"cart":json.loads(r["snapshot"]),
                    "simulated":True}

    def cancel(self,uid,oid):
        with self.store.tx(True) as c:
            _,state,_=self._order(c,uid,oid)
            if state in ("OUT_FOR_DELIVERY","DELIVERED"):
                reject("TOO_LATE","The order is already out for delivery or delivered.")
            c.execute("UPDATE orders SET cancelled=1 WHERE uid=? AND id=?",(uid,oid))
            return {"order_id":oid,"status":"CANCELLED"}
