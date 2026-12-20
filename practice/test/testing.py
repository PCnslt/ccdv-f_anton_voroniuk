import json
import requests
from dotenv import load_dotenv
from anthropic import Anthropic
from google import genai
from ddgs import DDGS

load_dotenv()
client = Anthropic()

MODEL="claude-sonnet-5-5"
GEMINI_MODEL="gemini-4-hydrogen"

def standard_webpage_search(query: str) -> list:
    # Searches the actual web (titles, links, snippets) for free with no API key
    with DDGS() as ddgs:
        results = list(ddgs.text(query, max_results=5))
    return results

def recent_news_articles_search(query:str):
    with DDGS() as ddgs:
        results=list(ddgs.news(query, max_results=5))
        return results

def ask_claude(message_text):
    response=client.messages.create(
        model=MODEL,
        max_tokens=200,
        output_config={"effort":"low"},
        # system=SYSTEM,
        messages=[{"role":"user","content":message_text}]
    )
    response_text = next(block.text for block in response.content if block.type=="text")
    return response_text

def get_url(url,params=None):
    response = requests.get(url,params=params, timeout=10)
    return response

def google_search(query:str):

    # client = genai.Client()
    # interaction = client.interactions.create(
    #     model=GEMINI_MODEL,
    #     input="Who won the euro 2024?",
    #     tools=[{"type": "google_search"}]
    # )
    # print(interaction.output_text)
    
    client = genai.Client()

    interaction = client.interactions.create(
        model=GEMINI_MODEL,
        input=query
    )
    print(interaction.output_text)

if __name__=="__main__":
    # message_text= input(":::::::")
    # print(ask_claude(message_text))
    query_text= "python"
    duckduckgo_url=f"https://api.duckduckgo.com/"
    duckduckgo_params={"q":query_text, "format":"json", "no_html":1}
    
    # url="https://opentdb.com/api.php?amount=10"
    # api_response = requests.get(duckduckgo_url, params=duckduckgo_params, timeout=10000)
    api_response= get_url(duckduckgo_url, duckduckgo_params)
    body = json.loads(api_response.content)
    
    related_topics = body["RelatedTopics"]
    first_urls=[]
    
    for topic in related_topics:
        first_urls.append(topic.get("FirstURL"))
        # pass
    # print(first_urls)
    # print("Answer:",json.dumps(body["RelatedTopics"][0],indent=2))
    
    # print(json.dumps(standard_webpage_search("washington dc"),indent=2))
    # print("=====================")
    # print(json.dumps(recent_news_articles_search("wha'ts the AAPL stock prices?"),indent=2))
    
    google_search("What's the laest news on DACA? Also, give me today's date.  If you have internet connection then why did you give me wrong date for today?")
    