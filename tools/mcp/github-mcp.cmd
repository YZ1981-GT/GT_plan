@echo off
setlocal
rem Launch github-mcp-server over stdio with the token of the logged-in gh CLI.
rem No token is stored on disk; re-run "gh auth login" if gh is logged out.
for /f "usebackq delims=" %%t in (`gh auth token`) do set "GITHUB_PERSONAL_ACCESS_TOKEN=%%t"
if not defined GITHUB_PERSONAL_ACCESS_TOKEN (
  echo github-mcp: "gh auth token" returned nothing, run "gh auth login" first 1>&2
  exit /b 1
)
"%~dp0github-mcp-server.exe" stdio %*
