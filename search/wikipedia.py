# Live Wikipedia search — no local storage needed
# pip install wikipedia-api

import wikipediaapi

wiki = wikipediaapi.Wikipedia(language="en", user_agent="TriviaVault/1.0")


def search(query, sentences=5):
    page = wiki.page(query)
    if not page.exists():
        return None
    return {
        "title":   page.title,
        "summary": " ".join(page.summary.split(".")[:sentences]),
        "url":     page.fullurl,
    }
