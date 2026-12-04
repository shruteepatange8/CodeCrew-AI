import uvicorn


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8001,
        reload=True,
        reload_dirs=["app"],
        reload_excludes=[
            "generated_projects/**",
            "**/generated_projects/**",
            "**/.test-venv/**",
            "**/test.db",
            "**/*.db",
            "**/.pytest_cache/**",
            "**/__pycache__/**",
            "**/node_modules/**",
            "**/test_report*.xml",
            "**/*.pyc",
        ],
    )
