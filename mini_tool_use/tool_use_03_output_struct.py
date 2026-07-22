
from anthropic import Anthropic
from dotenv import load_dotenv
import json


load_dotenv()


client = Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")

tools = [
    {
        "name": "print_sentiment_scores",
        "description": "Prints the sentiment scores of a given text.",
        "input_schema": {
            "type": "object",
            "properties": {
                "positive_score": {"type": "number", "description": "The positive sentiment score, ranging from 0.0 to 1.0."},
                "negative_score": {"type": "number", "description": "The negative sentiment score, ranging from 0.0 to 1.0."},
                "neutral_score": {"type": "number", "description": "The neutral sentiment score, ranging from 0.0 to 1.0."}
            },
            "required": ["positive_score", "negative_score", "neutral_score"]
        }
    }
]

tweet = "I'm a HUGE hater of pickles.  I actually despise pickles.  They are garbage."

# query = f"""
# <text>
# {tweet}
# </text>

# Only use the print_sentiment_scores tool.
# """.format(tweet)

# # Send the query to the Anthropic API
# response = client.messages.create(
#     model="deepseek-v4-flash",
#     max_tokens=4096,
#     tools=tools,
#     messages=[{"role": "user", "content": query}]
# )
# print(response.content)

def analyze_sentiment(content):

    query = f"""
    <text>
    {content}
    </text>

    Only use the print_sentiment_scores tool.
    """

    response = client.messages.create(
        model="deepseek-v4-flash",
        max_tokens=4096,
        tools=tools,
        tool_choice={"type": "tool", "name": "print_sentiment_scores"},
        thinking={"type": "disabled"},
        messages=[{"role": "user", "content": query}]
    )
    print(response.content)

    json_sentiment = None
    for content in response.content:
        if content.type == "tool_use" and content.name == "print_sentiment_scores":
            json_sentiment = content.input
            break

    if json_sentiment:
        print("Sentiment Analysis (JSON):")
        print(json.dumps(json_sentiment, indent=2))
    else:
        print("No sentiment analysis found in the response.")


analyze_sentiment(tweet)
