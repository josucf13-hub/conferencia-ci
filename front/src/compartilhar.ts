import { Linking } from 'react-native';

import { buscar } from './api';
import { recusaDoServidor } from './mensagem';

/** Os PDF que guardadas.ts já deixou no aparelho e valem para a Nota como ela está. O toque usa a cópia: baixar depois
 * dele demora na rede fraca, e o iPhone recusa a folha de compartilhar quando o toque já ficou longe. */
export const prontos = new Set<string>();

// Compartilha um arquivo do servidor (PDF, XML, ZIP) pela folha de compartilhar do aparelho (Web Share API, com
// arquivos). Sem ela (navegador de computador) ou se ela falhar, baixa o arquivo. No app instalado: compartilhar.native.ts.
/** `soBaixar`: o botão Baixar, do computador, que não abre a folha. */
// `guardar` falso (o contador convidado): nenhuma cópia do aparelho serve.
export async function compartilhar(url: string, nome: string, tipo: string, soBaixar = false, guardar = true) {
  const arquivo = new File([await ler(url, tipo, guardar)], nome, { type: tipo });
  const nav = globalThis.navigator as Navigator | undefined;
  if (!soBaixar && nav?.canShare?.({ files: [arquivo] })) {
    try {
      await nav.share({ files: [arquivo], title: nome });
      return 'compartilhado';
    } catch (e) {
      if ((e as Error).name === 'AbortError') return 'compartilhado'; // fechar a folha não é erro
    }
  }
  const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(arquivo), download: nome });
  link.click();
  URL.revokeObjectURL(link.href);
  return 'baixado';
}

// Abre direto no navegador, com o cookie da sessão (o XML).
export const abrir = (url: string, _nome: string, _tipo: string): Promise<unknown> => Linking.openURL(url);

// Ver o PDF na tela. No navegador é o mesmo caminho, que o service worker enxerga.
export const verPdf = compartilhar;

async function ler(url: string, tipo: string, guardar: boolean) {
  const guardado = guardar && prontos.has(url) ? await caches.match(url).catch(() => undefined) : undefined;
  if (guardado) return guardado.blob();
  const resposta = await buscar(url, { headers: { Accept: `${tipo}, application/json` } });
  if (!resposta.ok) {
    throw recusaDoServidor(await resposta.json().catch(() => ({})));
  }
  return resposta.blob();
}
