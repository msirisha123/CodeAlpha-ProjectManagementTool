# TaskFlow
Local collaborative project management demo. Python 3.10+ recommended.

Windows VS Code terminal (PowerShell):
```
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```
Open http://127.0.0.1:5000. Register two users in separate browser profiles, create a project, add the second username, create and assign tasks, edit status, and comment. Notifications are stored in SQLite. Socket.IO pushes change alerts; click Refresh board to load changes. Internet access is required for the Socket.IO browser CDN. The local development server is not intended for public deployment. All project members may edit/delete tasks; only owners add members. No drag-and-drop. Stop with Ctrl+C.
# CodeAlpha-ProjectManagementTool
