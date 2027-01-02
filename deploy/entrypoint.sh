#!/bin/sh
# O volume de sites é persistente; os assets vêm sempre da imagem em uso.
set -e
rm -rf /home/frappe/frappe-bench/sites/assets
ln -s /home/frappe/frappe-bench/assets /home/frappe/frappe-bench/sites/assets
exec "$@"
