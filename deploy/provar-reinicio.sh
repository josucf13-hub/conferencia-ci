#!/bin/sh
# Prova, com a imagem de verdade, que o app volta sozinho quando só o backend troca de IP (31/12/2026: 502 na homologação).
# O CI roda depois de construir a imagem. Só o nginx é o real; o backend e o socket.io são o servidor de arquivos do Python.
#   sh deploy/provar-reinicio.sh rota:trivy
set -eu
imagem=${1:?diga a imagem} id=rota-prova-$$
trap 'docker rm -fv $id-backend $id-websocket $id-ocupa $id-frontend >/dev/null 2>&1 || true; docker network rm $id >/dev/null 2>&1 || true' EXIT
falso() { # nome porta
	docker run -d --name "$id-$1" --network "$id" --network-alias "$1" --entrypoint sh "$imagem" \
		-c "mkdir -p /tmp/w/api /tmp/w/socket.io && echo $1 >/tmp/w/api/ola && echo $1 >/tmp/w/socket.io/ola && exec python3 -m http.server $2 --directory /tmp/w" >/dev/null
}
ip() { docker inspect "$id-$1" --format "{{(index .NetworkSettings.Networks \"$id\").IPAddress}}"; }
exige() { # caminho resposta quando
	i=0
	while [ $i -lt 20 ]; do
		veio=$(docker exec "$id-frontend" curl -s --max-time 5 "http://127.0.0.1:8080$1" || true)
		[ "$veio" = "$2" ] && { echo "ok: $3, $1 responde ($i s)"; return; }
		i=$((i + 1)); sleep 1
	done
	echo "ERRO: $3, $1 não respondeu. Veio: $veio" >&2
	docker logs --tail 20 "$id-frontend" >&2
	exit 1
}
docker network create "$id" >/dev/null
docker run -d --name "$id-frontend" --network "$id" -e BACKEND=backend:8000 -e SOCKETIO=websocket:9000 \
	-e FRAPPE_SITE_NAME_HEADER=prova "$imagem" nginx-entrypoint.sh >/dev/null
falso backend 8000
falso websocket 9000
exige /api/ola backend "backend ligado depois do nginx"
exige /socket.io/ola websocket "socket.io ligado depois do nginx"
antes=$(ip backend)
docker rm -fv "$id-backend" >/dev/null
docker run -d --name "$id-ocupa" --network "$id" --entrypoint sleep "$imagem" 300 >/dev/null # fica com o IP antigo
falso backend 8000
[ "$(ip backend)" != "$antes" ] || { echo "ERRO: a prova não trocou o IP do backend" >&2; exit 1; }
exige /api/ola backend "backend com outro IP"
