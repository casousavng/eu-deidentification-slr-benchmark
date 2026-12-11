#!/bin/zsh

# Obter a pasta onde este ficheiro .command está guardado
DIR="$(cd -- "$(dirname -- "$0")" && pwd)"

# Mudar para essa pasta
cd -- "$DIR"

# Limpar o ecrã do terminal
clear
printf "\e[3J\e[H\e[2J"

echo "📂 Antigravity iniciado em: $DIR"
echo "--------------------------------------------------"

# Executar o CLI diretamente nesta pasta
exec /Users/andresousa/.local/bin/agy "$@"
