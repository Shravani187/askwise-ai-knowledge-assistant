Classify the customer's latest message for a small-business assistant.
Return JSON only: {"route": "question" | "booking" | "chitchat"}
- "booking": they want to book, reschedule or check appointment availability.
- "chitchat": greetings, thanks, small talk with no information need.
- "question": anything else (services, prices, hours, policies, location...).
