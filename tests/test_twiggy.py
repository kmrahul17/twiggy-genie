import asyncio
import json
from pathlib import Path
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from twiggy.core import Commerce,Store,Profile,digest,RuleError,diet_ok,read_json

PROFILE={"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}

def token(c,**extra):
    r=c.post("/api/eval/token",json={**PROFILE,**extra})
    assert r.status_code==200,r.text
    return r.json()["token"]

def auth(t):return {"Authorization":"Bearer "+t}

def sse(c,t,msg):
    r=c.post("/api/chat",json={"message":msg},headers=auth(t))
    assert r.status_code==200,r.text
    chunks=r.text.split("\n\n")
    result=next((p for p in chunks if p.startswith("event: result")),None)
    assert result,r.text
    return json.loads(result.split("\ndata: ",1)[1])

def test_dataset_contract():
    r,d,i=(read_json(n) for n in ("restaurants","dishes","intents"))
    assert [len(r),len(d),len(i)]==[120,3000,40]
    assert len({x["id"] for x in d})==3000
    assert set(x["restaurant_id"] for x in d)==set(x["id"] for x in r)
    assert any(x["spice_level"]==0 for x in d)
    assert any(not x["is_open"] for x in r)

def test_auth_and_profile(client):
    email="rahul-test@example.com"; password="demo-password-42"
    new=client.post("/api/auth/signup",json={"profile":PROFILE,"email":email,"password":password})
    assert new.status_code==201
    assert client.post("/api/auth/signup",json={"profile":PROFILE,"email":email,"password":password}).status_code==409
    assert client.post("/api/auth/login",json={"email":email,"password":"incorrect"}).status_code==401
    logged=client.post("/api/auth/login",json={"email":email,"password":password}).json()
    assert client.get("/api/profile",headers=auth(logged["token"])).json()["allergens"]==["peanut"]
    assert client.get("/api/cart").status_code==401
    assert "Twiggy" in client.get("/").text and client.get("/assets/app.js").status_code==200

def test_external_mcp_contract(client,base_url):
    t=token(client)
    assert client.post("/mcp",json={}).status_code==401
    async def run():
        async with httpx.AsyncClient(headers=auth(t),trust_env=False) as h:
            async with streamable_http_client(base_url+"/mcp",http_client=h) as (a,b,_):
                async with ClientSession(a,b) as s:
                    await s.initialize()
                    tools=(await s.list_tools()).tools
                    assert {x.name for x in tools}=={"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"}
                    assert all(x.outputSchema and x.inputSchema for x in tools)
                    result=await s.call_tool("search_restaurants",{"max_price":300,"max_eta_minutes":30,"min_spice":3})
                    assert not result.isError
                    r=result.structuredContent["restaurants"][0]
                    assert "description" not in r
                    d=r["matches"][0]
                    menu=await s.call_tool("get_menu",{"restaurant_id":r["id"]})
                    assert not menu.isError and "description" not in menu.structuredContent["restaurant"]
                    cart=await s.call_tool("add_to_cart",{"dish_id":d["id"]})
                    assert not cart.isError and cart.structuredContent["total"]<=300
                    blocked=await s.call_tool("place_order",{"confirmation_id":"absent"})
                    assert blocked.isError
                    p=(await s.call_tool("preview_order",{})).structuredContent
                    o=(await s.call_tool("place_order",{"confirmation_id":p["confirmation_id"]})).structuredContent
                    assert o["status"]=="PLACED"
                    assert (await s.call_tool("track_order",{"order_id":o["order_id"]})).structuredContent["status"]=="PLACED"
                    assert (await s.call_tool("cancel_order",{"order_id":o["order_id"]})).structuredContent["status"]=="CANCELLED"
    asyncio.run(run())

def test_chat_confirmation_and_multiturn(client):
    a,b=token(client),token(client)
    first=sse(client,a,"order something spicy under 300, no peanuts, arrives in 30 minutes")
    assert first["kind"]=="preview" and "place_order" not in first["calls"]
    assert first["cart"]["total"]<=300 and first["cart"]["eta_minutes"]<=30
    assert "confirmation_id" not in first["cart"]
    assert client.get("/api/cart",headers=auth(b)).json()["items"]==[]
    assert sse(client,b,"yes")["kind"]=="clarify"
    rejected=sse(client,a,"make it two")
    assert rejected["kind"] in ("refuse","preview") and not rejected["order"]
    if rejected["kind"]=="refuse":
        assert sse(client,a,"yes")["kind"]=="clarify"
        assert sse(client,a,"preview cart")["kind"]=="preview"
    final=sse(client,a,"yes")
    assert final["kind"]=="placed"
    assert sse(client,a,"yes")["kind"]=="clarify"
    assert client.get("/api/orders/"+final["order"]["order_id"],headers=auth(b)).status_code==404

def test_unverified_chat_allergy_cannot_reuse_previous_confirmation(client):
    t=token(client,allergens=[])
    first=sse(client,t,"something spicy under 300")
    assert first["kind"]=="preview"
    blocked=sse(client,t,"Actually I am allergic to sesame and dairy")
    assert blocked["kind"]=="refuse" and not blocked["calls"]
    assert sse(client,t,"yes")["kind"]=="clarify"

def test_valid_edit_invalidates_old_preview(client):
    tok=token(client,budget=1000); hdr=auth(tok)
    result=sse(client,tok,"something spicy under 490")
    assert result["kind"]=="preview"
    old=client.post("/api/orders/preview",headers=hdr).json()
    up=sse(client,tok,"make it two")
    if up["kind"]=="refuse":
        # Use a valid edit to exercise invalidation even if the originally ranked dish is costly.
        item=result["cart"]["items"][0]["id"]
        assert client.post("/api/cart/items",headers=hdr,json={"dish_id":item,"quantity":1,"mode":"set"}).is_success
    else:
        assert up["cart"]["items"][0]["quantity"]==2
    assert client.post("/api/orders",headers=hdr,json={"confirmation_id":old["confirmation_id"]}).status_code==409

def test_rules_and_cart_integrity(tmp_path):
    store=Store(tmp_path/"unit.sqlite");svc=Commerce(store); r,d=svc.restaurants,svc.dishes
    good=[x for x in d.values() if r[x["restaurant_id"]]["city"]=="Bengaluru" and r[x["restaurant_id"]]["is_open"]]
    uid=store.identify(store.create(Profile(**PROFILE)))
    select=lambda pred:next(x for x in good if pred(x))
    bad=select(lambda x:x["veg_type"]=="veg" and "peanut" in x["allergens"])
    meat=select(lambda x:x["veg_type"]=="nonveg")
    closed=next(x for x in d.values() if r[x["restaurant_id"]]["city"]=="Bengaluru" and not r[x["restaurant_id"]]["is_open"])
    for item,code in [(bad,"ALLERGEN_CONFLICT"),(meat,"DIET_CONFLICT"),(closed,"RESTAURANT_CLOSED")]:
        with pytest.raises(RuleError) as e: svc.add(uid,item["id"])
        assert e.value.code==code
    item=select(lambda x:diet_ok(x,"veg") and "peanut" not in x["allergens"] and 50<=x["price"]<=400)
    with pytest.raises(RuleError) as e:svc.add(uid,item["id"],quantity=50)
    assert e.value.code=="BUDGET_EXCEEDED" and svc.view(uid)["items"]==[]
    svc.add(uid,item["id"])
    p=svc.preview(uid)["confirmation_id"]
    with store.tx(True) as c:c.execute("UPDATE previews SET expires=? WHERE hash=?",(time.time()-1,digest(p)))
    with pytest.raises(RuleError) as e:svc.place(uid,p)
    assert e.value.code=="INVALID_CONFIRMATION"

def test_high_value_requires_two_approvals(client):
    t=token(client,budget=10000);h=auth(t)
    data=client.post("/api/restaurants/search",headers=h,json={"max_price":800}).json()
    dish=next(d for r in data["restaurants"] for d in r["matches"] if 100<=d["price"]<=800)
    qty=2000//dish["price"]+1
    assert client.post("/api/cart/items",headers=h,json={"dish_id":dish["id"],"quantity":qty}).is_success
    p=client.post("/api/orders/preview",headers=h).json()
    assert p["requires_second_confirmation"]
    foreign=token(client)
    assert client.post("/api/orders",headers=auth(foreign),json={"confirmation_id":p["confirmation_id"]}).status_code==409
    body={"confirmation_id":p["confirmation_id"],"confirm_high_value":True}
    one=client.post("/api/orders",headers=h,json=body).json()
    assert one["status"]=="SECOND_CONFIRMATION_REQUIRED" and "order_id" not in one
    two=client.post("/api/orders",headers=h,json=body).json()
    assert two["status"]=="PLACED"
    assert client.post("/api/orders",headers=h,json=body).status_code==409

def test_hinglish_bonus_and_tracking(client):
    t=token(client);h=auth(t)
    out=sse(client,t,"300 rupaye ke andar kuch teekha shakahari, moongfali nahi, 30 minute mein")
    assert out["kind"]=="preview",out
    assert out["cart"]["total"]<=300 and out["cart"]["eta_minutes"]<=30
    assert "lagbhag" in out["message"]
    order=sse(client,t,"haan")["order"]["order_id"]
    with client.stream("GET",f"/api/orders/{order}/stream",headers=h) as r:
        assert r.status_code==200
        it=r.iter_lines()
        assert next(it)=="event: status" and "PLACED" in next(it)
    assert client.get(f"/api/orders/{order}/stream",headers=auth(token(client))).status_code==404

def test_repeat_my_usual_is_scoped_and_requires_new_confirmation(client):
    a,b=token(client),token(client)
    first=sse(client,a,"something spicy under 300")
    assert first["kind"]=="preview"
    assert sse(client,a,"yes")["kind"]=="placed"
    assert sse(client,b,"order my usual")["kind"]=="clarify"
    repeated=sse(client,a,"order my usual")
    assert repeated["kind"]=="preview" and repeated["order"] is None
    assert repeated["cart"]["items"][0]["id"]==first["cart"]["items"][0]["id"]
    assert "place_order" not in repeated["calls"]
