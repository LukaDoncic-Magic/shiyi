#!/bin/zsh
cd -- "${0:A:h}" || exit 1
for interpreter in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [[ -x "$interpreter" ]] && "$interpreter" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    exec "$interpreter" app.py
  fi
done
echo '拾忆需要带 Tk 的 Python 3.10 或更高版本。请使用 python.org 的 macOS 安装包。'
read -k 1 '?按任意键关闭。'
