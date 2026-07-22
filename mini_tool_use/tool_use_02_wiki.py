import os
from anthropic import Anthropic
from dotenv import load_dotenv
import wikipedia

wikipedia.set_user_agent("ResearchBot/1.0 (https://example.com)")

load_dotenv()

client = Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")


def generate_wikipedia_reading_list(research_topic, article_titles):
    wikipedia_articles = []
    for t in article_titles:
        results = wikipedia.search(t)
        try:
            page = wikipedia.page(results[0])
            title = page.title
            url = page.url
            wikipedia_articles.append({"title": title, "url": url})
        except:
            continue
    add_to_research_reading_file(wikipedia_articles, research_topic)

def add_to_research_reading_file(articles, topic):
    os.makedirs("./output", exist_ok=True)
    with open("./output/research_reading.md", "a", encoding="utf-8") as file:
        file.write(f"## {topic} \n")
        for article in articles:
            title = article["title"]
            url = article["url"]
            file.write(f"* [{title}]({url}) \n")
        file.write(f"\n\n")

research_tool = {
    "name": "generate_wikipedia_reading_list",
    "description": "Generates a reading list of Wikipedia articles for a given research topic. The user provides a research topic and a list of potential Wikipedia article titles. The function searches Wikipedia for real articles matching those titles and saves the results to a markdown file.",
    "input_schema": {
        "type": "object",
        "properties": {
            "research_topic": {
                "type": "string",
                "description": "The research topic to find Wikipedia articles about."
            },
            "article_titles": {
                "type": "array",
                "items": {"type": "string"},
                "description": "A list of potential Wikipedia article titles to search for."
            }
        },
        "required": ["research_topic", "article_titles"]
    }
}

def get_research_help(topic, num_articles=3):
    messages = [{
        "role": "user",
        "content": f"I need help gathering research on the topic: '{topic}'. Please generate a list of {num_articles} potential Wikipedia article titles that would be useful for researching this topic."
    }]

    response = client.messages.create(
        model="deepseek-v4-flash",
        messages=messages,
        max_tokens=1024,
        tools=[research_tool]
    )

    if response.stop_reason == "tool_use":
        tool_use = next(block for block in response.content if block.type == "tool_use")
        tool_name = tool_use.name
        tool_input = tool_use.input
        print(tool_name, tool_input)

        if tool_name == "generate_wikipedia_reading_list":
            research_topic = tool_input["research_topic"]
            article_titles = tool_input["article_titles"]
            generate_wikipedia_reading_list(research_topic, article_titles)
            print(f"Added {len(article_titles)} articles about '{research_topic}' to output/research_reading.md")

    elif response.stop_reason == "end_turn":
        text = next(block.text for block in response.content if block.type == "text")
        print(text)

get_research_help("Pirates Across The World", 7)
