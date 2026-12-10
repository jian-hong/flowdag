# Record with: bash scripts/record_demo.sh
Output assets/demo.gif

Set Shell "bash"
Set FontSize 16
Set Width 1100
Set Height 640
Set Theme "Catppuccin Mocha"
Set Padding 24

Hide
Type "cd REPO_ROOT && export PATH=REPO_ROOT/.venv/bin:$PATH"
Enter
Sleep 400ms
Show

Type `flowdag run "summarize this CSV and plot a chart"`
Enter
Sleep 5s