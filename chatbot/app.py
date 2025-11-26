import os, sys
import json
from chatbot import (invoke)
import time


def extract_data(body):
    return {
        'question': body.get('question'),
        'metadata': body.get('metadata'),
    }, body.get('session_state')

def lambda_handler(event, context):
    print('---------------------------------')
    try:
        body = json.loads(event.get('body', '{}'))
        print('BODY:', body)
    except json.JSONDecodeError:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "Invalid JSON format"})
        }

    input_data, session_state = extract_data(body)
    if not all(input_data.values()):
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "Missing required parameters"})
        }
    
    question = input_data.get('question')
    metadata = input_data.get('metadata', None)
    data = invoke(question, metadata, session_state)

    print("RESULT:", data)
    print("**new**")

    return {
        "statusCode": 200,
        "body": json.dumps(data)
    }