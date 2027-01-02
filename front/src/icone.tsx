// Ícone do protótipo aprovado, desenhado em SVG na web. A cor vem do tema (variável CSS), por isso vai no style.
import { createElement } from 'react';

import { ICONES, type NomeIcone } from './icones';

export function Icone({ nome, tamanho = 24, cor }: { nome: NomeIcone; tamanho?: number; cor: string }) {
  return createElement('svg', {
    width: tamanho,
    height: tamanho,
    viewBox: '0 0 24 24',
    fill: 'none',
    'aria-hidden': true,
    focusable: false,
    style: { stroke: cor, strokeWidth: 2, strokeLinecap: 'round', strokeLinejoin: 'round', flexShrink: 0, display: 'block' },
    dangerouslySetInnerHTML: { __html: ICONES[nome] },
  });
}
