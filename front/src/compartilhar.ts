import { buscar } from './api';
import { recusaDoServidor } from './mensagem';

/** Os PDF que guardadas.ts já deixou no aparelho e valem para a Nota como ela está. O toque usa a cópia: baixar depois
 * dele demora na rede fraca, e o iPhone recusa a folha de compartilhar quando o toque já ficou longe. */
export const prontos = new Set<string>();

// Compartilha um arquivo do servidor (PDF, XML, ZIP) pela folha de compartilhar do aparelho (Web Share API, com
// arquivos). Sem ela (navegador de computador) ou se ela falhar, baixa o arquivo.
/** `soBaixar`: o botão Baixar, do computador, que não abre a folha. */
export async function compartilhar(url: string, nome: string, tipo: string, soBaixar = false) {
  const arquivo = new File([await ler(url, tipo)], nome, { type: tipo });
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

async function ler(url: string, tipo: string) {
  const guardado = prontos.has(url) ? await caches.match(url).catch(() => undefined) : undefined;
  if (guardado) return guardado.blob();
  const resposta = await buscar(url, { headers: { Accept: `${tipo}, application/json` } });
  if (!resposta.ok) {
    throw recusaDoServidor(await resposta.json().catch(() => ({})));
  }
  return resposta.blob();
}
