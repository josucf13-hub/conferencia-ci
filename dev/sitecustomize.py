"""Só no dev/wt: cada conexão ao MariaDB roda como no servidor (deploy/homologacao/compose.yaml), com a
innodb_snapshot_isolation desligada. Pela sessão, porque o MariaDB do Mac é de outros benches também."""

from functools import partialmethod

try:
	from MySQLdb.connections import Connection
except ImportError:  # o Python do comando bench, que não fala com o banco
	pass
else:
	Connection.__init__ = partialmethod(Connection.__init__, init_command="set session innodb_snapshot_isolation = 0")
