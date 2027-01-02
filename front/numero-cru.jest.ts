// Em todo teste de tela: antes de cada toque ou digitação e no fim, a tela inteira passa pela checagem de número cru.
import { fireEvent, screen } from '@testing-library/react-native';

import { crus } from './numero-cru';

type No = { props?: Record<string, unknown>; children?: (No | string)[] | null } | string | null;
const LIVRE = /PIX|e-mail|CNH/i; // a chave PIX fica como a pessoa cadastrou no banco, e o registro da CNH não tem pontos

function textos(no: No | No[], saida: string[] = []): string[] {
  if (Array.isArray(no)) no.forEach((n) => textos(n, saida));
  else if (no && typeof no !== 'string') {
    const { props = {}, children } = no;
    const rotulo = String(props['aria-label'] ?? props.accessibilityLabel ?? '');
    saida.push(rotulo);
    if (typeof props.value === 'string' && !LIVRE.test(rotulo)) saida.push(props.value);
    const filhos = (children ?? []) as (No | string)[];
    saida.push(filhos.filter((f) => typeof f === 'string').join(''));
    filhos.forEach((f) => typeof f !== 'string' && textos(f, saida));
  }
  return saida;
}

const achados = new Set<string>();
function conferir() {
  let arvore: No | No[] = null;
  try {
    arvore = screen.toJSON() as No;
  } catch {
    return; // teste sem tela
  }
  crus(textos(arvore)).forEach((c) => achados.add(c));
}

for (const nome of ['press', 'changeText'] as const) {
  const original = fireEvent[nome] as (...a: unknown[]) => unknown;
  (fireEvent as unknown as Record<string, unknown>)[nome] = (...a: unknown[]) => {
    conferir();
    return original(...a);
  };
}
beforeEach(() => achados.clear());
afterEach(() => {
  conferir();
  if (achados.size) throw new Error(`Número cru na tela (use src/formatos.ts):\n${[...achados].join('\n')}`);
});
