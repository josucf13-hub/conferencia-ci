#!/bin/sh
# Roda na construção da imagem. O modelo do Frappe acha o IP do backend uma vez só, ao ligar o nginx: reiniciado só o
# backend, o Docker lhe dá outro IP e o app responde 502 até alguém reiniciar o frontend (31/12/2026). Com o nome numa
# variável, o nginx pergunta de novo ao DNS do Docker. O `resolve` do upstream só existe a partir do nginx 1.27.3.
set -eu
modelo=${1:-/templates/nginx/frappe.conf.template}
sed -i.antes \
	-e '/^upstream backend-server {/,/^}/d' \
	-e '/^upstream socketio-server {/,/^}/d' \
	-e 's|^server {|&\n\tresolver 127.0.0.11 valid=5s;\n\tset $servico_app ${BACKEND};\n\tset $servico_socketio ${SOCKETIO};|' \
	-e 's|http://backend-server;|http://$servico_app;|' \
	-e 's|http://socketio-server;|http://$servico_socketio;|' "$modelo"
rm "$modelo.antes"
# Se o Frappe mudar o modelo, a imagem não sai pela metade.
[ "$(grep -c 'proxy_pass  *http://$servico_' "$modelo")" = 2 ] && [ "$(grep -c '^	set $servico_' "$modelo")" = 2 ] &&
	! grep -qE '^upstream |backend-server|socketio-server' "$modelo" || { echo "ERRO: o modelo do nginx do Frappe mudou" >&2; exit 1; }
