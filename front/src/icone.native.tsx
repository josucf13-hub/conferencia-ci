// shortcut: no celular o ícone ainda não aparece (falta react-native-svg); a palavra de cada selo e aba segue. Trocar
// quando o app nativo entrar na loja.
import { Text } from 'react-native';

import type { NomeIcone } from './icones';

// As setas não têm palavra ao lado que diga o que elas dizem (abre, anterior, seguinte): saem como letra.
const SETAS: Partial<Record<NomeIcone, string>> = { 'chevron-down': '▾', 'chevron-left': '‹', 'chevron-right': '›' };

export function Icone({ nome, tamanho = 24, cor }: { nome: NomeIcone; tamanho?: number; cor: string }) {
  const seta = SETAS[nome];
  return seta ? <Text aria-hidden style={{ color: cor, fontSize: tamanho, lineHeight: tamanho * 1.2, fontWeight: '700' }}>{seta}</Text> : null;
}
