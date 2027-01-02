// A marca do ambiente que toda tela mostra. Vem no index.html (rota/web.py) e muda quando a pessoa troca o certificado:
// o de verdade fala com a homologação da SEFAZ, e o fictício fica no Simulado.
import { useSyncExternalStore } from 'react';

type Pagina = { rota?: { marca?: string | null } };
const ouvintes = new Set<() => void>();
const atual = () => (globalThis as Pagina).rota?.marca ?? null;

export function mudarMarca(marca?: string | null) {
  if (marca === undefined || marca === atual()) return;
  (globalThis as Pagina).rota = { ...(globalThis as Pagina).rota, marca };
  ouvintes.forEach((avisar) => avisar());
}

export const useMarca = () => useSyncExternalStore((avisar) => (ouvintes.add(avisar), () => ouvintes.delete(avisar)), atual, () => null);
