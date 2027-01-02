// A foto da DANFE lida no celular (#99). Só o app instalado lê (leitor-danfe.native.ts); na web a foto vai ao servidor.
export type Pagina = { largura: number; altura: number; linhas: { texto: string; confianca: number; caixa: number[][] }[] };

export const leitorNoAparelho = false;

export async function lerNoAparelho(_uri: string): Promise<Pagina[] | undefined> {
  return undefined;
}
