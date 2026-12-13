"""Start the research service on the same loopback address as the manual command."""


def main():
    import uvicorn

    uvicorn.run("scripts.api.main:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
