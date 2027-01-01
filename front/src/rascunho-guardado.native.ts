// Rascunho sem sinal (#68) no app instalado (#99): um arquivo por Nota, em AES-GCM, com a chave no cofre do sistema.
import { Directory, File, Paths } from 'expo-file-system';

import { gravarCifrado, lerCifrado } from './cifrado';
import { apagar } from './cofre';
import type { Rascunho } from './rascunho-guardado';
import { papelDaTela } from './papel';
import { esquecerSessao } from './servidor.native';

const PASTA = new Directory(Paths.document, 'rascunhos');

/** Vai junto o papel da tela (#122): sobe só com a pessoa nele. */
export async function guardar(id: string, corpo: Record<string, unknown>, formulario?: Record<string, unknown>) {
  await gravarCifrado(new File(PASTA, id), new TextEncoder().encode(JSON.stringify({ corpo: { papel: papelDaTela(), ...corpo }, formulario })));
}

export async function listar(): Promise<Rascunho[]> {
  const arquivos = PASTA.exists ? PASTA.list() : [];
  const rascunhos: Rascunho[] = [];
  for (const arquivo of arquivos as File[]) {
    try {
      const lido = JSON.parse(new TextDecoder().decode(await lerCifrado(arquivo)));
      rascunhos.push({ id: arquivo.name, ...(lido.corpo && !lido.metodo ? lido : { corpo: lido }) }); // antes, só o corpo era guardado
    } catch {} // veio no backup de outro celular, sem a chave: não abre, e não pode esconder os outros
  }
  return rascunhos;
}

export async function remover(id: string) {
  const arquivo = new File(PASTA, id);
  if (arquivo.exists) arquivo.delete();
}

// Na web, quem entra apaga o que outra pessoa deixou no navegador. Aqui quem faz isso é o login (servidor.native.ts).
export const assumirAparelho = async () => false;

// Ao Sair e ao excluir a conta (#72): os rascunhos, a chave deles e a sessão saem do aparelho, e com a sessão
// as Notas guardadas.
export async function apagarTudo() {
  if (PASTA.exists) PASTA.delete();
  await esquecerSessao();
  await Promise.all([apagar('rascunhos'), apagar('dono')]);
}
