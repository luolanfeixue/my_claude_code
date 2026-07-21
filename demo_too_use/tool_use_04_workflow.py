import wikipedia
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

wikipedia.set_user_agent("ResearchBot/1.0 (https://example.com)")

client = Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")


def get_article(search_term):
    results = wikipedia.search(search_term)
    first_result = results[0]
    page = wikipedia.page(first_result, auto_suggest=False)
    return page.content


article_search_tool = {
    "name": "get_article",
    "description": "A tool to retrieve an up to date Wikipedia article.",
    "input_schema": {
        "type": "object",
        "properties": {
            "search_term": {"type": "string",
                            "description": "The search term to find a wikipedia article by title"},
        },
        "required": ["search_term"]
    }
}

def answer_question(question):
    messages = [{"role": "user", "content": question}]
    response = client.messages.create(
        model="deepseek-v4-flash",
        messages=messages,
        max_tokens=1024,
        tools=[article_search_tool]
    )

    if response.stop_reason == "tool_use":
        tool_use = response.content[-1]
        tool_name = tool_use.name
        tool_input = tool_use.input
        #Add Claude's tool use call to messages:
        messages.append({"role": "assistant", "content": response.content})
        if tool_name == "get_article":
            search_term = tool_input["search_term"]
            wiki_result = get_article(search_term) #get wikipedia article content
            #construct our tool_result message
            tool_response = {
                "role": "user",
                "content": [
                    {
                    "type": "tool_result",
                    "tool_use_id": tool_use.id,
                    "content": wiki_result
                    }
                ]
                }
            messages.append(tool_response)
            #respond back to Claude
            response = client.messages.create(
                model="deepseek-v4-flash",
                messages=messages,
                max_tokens=1024,
                tools=[article_search_tool]
            )
            print("Claude's final answer:")
            print(response.content[-1].text)
        else:
            print("Claude did not call our tool")
            print(response.content[-1].text)
        # print(messages)
        
    else:
        return response.content[0].text

answer_question("Who won the 2024 F1 Australian Grand Prix")