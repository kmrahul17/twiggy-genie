"""Deployment acceptance check, using only fresh test profiles and simulated orders."""
import argparse
import asyncio
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

TOOLS={"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"}
PROFILE={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}

def need(condition,message):
    if not condition: raise RuntimeError(message)

async def verify(url,require_groq=False):
    async with httpx.AsyncClient(base_url=url,timeout=35,trust_env=False) as plain:
        home=await plain.get("/")
        home.raise_for_status()
        need("Twiggy Genie" in home.text,"Wrong application homepage.")
        health=(await plain.get("/health")).raise_for_status().json()
        need(health.get("catalogue")=={"restaurants":120,"dishes":3000} and health.get("simulation") is True,
             "Catalogue missing or target is not the simulation.")
        if require_groq: need(health.get("llm_configured"),"Groq is not configured on the server.")
        need((await plain.post("/mcp",json={})).status_code==401,"Unauthenticated MCP did not return 401.")
        token=(await plain.post("/api/eval/token",json=PROFILE)).raise_for_status().json()["token"]
        token2=(await plain.post("/api/eval/token",json=PROFILE)).raise_for_status().json()["token"]
        headers={"Authorization":"Bearer "+token}; isolated={"Authorization":"Bearer "+token2}
        async with httpx.AsyncClient(headers=headers,timeout=25,trust_env=False) as http:
            async with streamable_http_client(url+"/mcp",http_client=http) as (a,b,_):
                async with ClientSession(a,b) as mcp:
                    await mcp.initialize()
                    tools=(await mcp.list_tools()).tools
                    need({tool.name for tool in tools}==TOOLS and all(t.inputSchema and t.outputSchema for t in tools),
                         "Published MCP schemas or tools are incomplete.")
                    bad=await mcp.call_tool("place_order",{"confirmation_id":"missing-preview"})
                    need(bad.isError,"A missing preview was not refused.")
        text="Order something spicy under ₹300, no peanuts, arriving within 30 minutes."
        turn=(await plain.post("/api/chat",headers=headers,json={"message":text})).raise_for_status()
        import json
        def read_turn(response):
            data=next((part.split("\ndata: ",1)[1] for part in response.text.split("\n\n")
                       if part.startswith("event: result\n")),None)
            need(data,"Agent did not return a completed result.")
            return json.loads(data)
        preview=read_turn(turn)
        need(preview["kind"]=="preview" and preview["order"] is None and "preview_order" in preview["calls"]
             and "place_order" not in preview["calls"],"Agent did not stop at the preview.")
        cart=preview["cart"]
        need(0<cart["total"]<=300 and cart["eta_minutes"]<=30 and
             all(r["veg_type"]=="veg" and "peanut" not in r["allergens"] for r in cart["items"]),
             "Agent proposed a cart outside the test constraints.")
        if require_groq: need(preview["provider"]=="groq","Configured Groq did not produce this turn.")
        other=(await plain.get("/api/cart",headers=isolated)).raise_for_status().json()
        need(not other["items"],"Another user could see this basket.")
        final=read_turn((await plain.post("/api/chat",headers=headers,json={"message":"yes"})).raise_for_status())
        need(final["kind"]=="placed","Explicit confirmation did not place the simulated order.")
        oid=final["order"]["order_id"]
        need((await plain.get("/api/orders/"+oid,headers=isolated)).status_code==404,
             "A second user could see the order.")
        own=(await plain.get("/api/orders/"+oid,headers=headers)).raise_for_status().json()
        need(own["simulated"] is True,"Tracking did not return a simulated order.")
        print("PASS: homepage, 3,120 catalog entries, 8 authenticated MCP tools, blocked unconfirmed order, safe preview, explicit confirmation, tracking and user isolation.")
        print("Agent provider:",preview["provider"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base_url"); p.add_argument("--require-groq",action="store_true")
    a=p.parse_args()
    url=a.base_url.rstrip("/")
    u=urlsplit(url)
    if (u.scheme!="https" and not (u.scheme=="http" and u.hostname in ("127.0.0.1","localhost"))
        or not u.hostname or u.username or u.query or u.fragment or u.path):
        p.error("Use the app's HTTPS origin, or a local http://127.0.0.1 origin.")
    asyncio.run(verify(url,a.require_groq))

if __name__=="__main__":main()
