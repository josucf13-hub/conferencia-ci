// A casca do app, a do protótipo aprovado. No celular, o topo com a marca e o menu Início, Notas, Plano e Eu
// embaixo; a partir de 960 px, o painel do lado (lado.tsx) e a tela numa folha clara. Entrar, Entidade e contador não têm
// casca, e o Frete só tem a do computador.
import { Link, usePathname, type Href } from 'expo-router';
import type { ReactNode } from 'react';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { Icone } from './icone';
import type { NomeIcone } from './icones';
import { Lado } from './lado';
import { MARCA } from './identidade';
import { useSoDirige } from './para-emitir';
import { useLargo } from './pecas';
import { alvo, cor, letra, raio } from './tema';

const ABAS: [Href, string, NomeIcone, string[]][] = [
  ['/inicio', 'Início', 'house', ['/inicio']],
  ['/notas', 'Notas', 'files', ['/notas', '/nota', '/preparada', '/preparadas']],
  ['/plano', 'Plano', 'receipt', ['/plano']],
  ['/eu', 'Eu', 'user', ['/eu', '/documentos', '/chamados', '/empresa']],
];

const DE_QUEM_DIRIGE: typeof ABAS = [['/inicio', 'Viagens', 'truck', ['/inicio', '/viagens', '/viagem']], ABAS[3]];

// Entidade e contador não são de caminhoneiro e ficam fora do menu. As telas do Frete estão no menu do computador
// (menu.ts); no celular, elas seguem sem o topo e sem o Início, Notas, Plano e Eu.
const SEM_CASCA = (caminho: string) => caminho === '/' || caminho === '/entrar' || ['/entidade', '/contador'].some((c) => caminho.startsWith(c));

// Os links do e-mail (#102, #112) abrem sem login: o menu pediria ao servidor os dados de quem não entrou, e a tela diria "Você saiu".
const SEM_LOGIN = (caminho: string) => /^\/frete\/(entrega|motorista)$/.test(caminho) && !!globalThis.document && !/(?:^|; )user_id=(?!Guest(?:;|$))[^;]/.test(document.cookie);
const semMenu = (caminho: string) => SEM_CASCA(caminho) || SEM_LOGIN(caminho);

/** No computador a etiqueta do Simulado fica no menu do lado; nas telas sem ele, e no celular, na faixa do topo. */
export const useComLado = () => {
  const largo = useLargo();
  return !semMenu(usePathname()) && largo;
};

export function Casca({ children, marca }: { children: ReactNode; marca?: string | null }) {
  const caminho = usePathname();
  const largo = useLargo();
  const sem = semMenu(caminho);
  const abas = useSoDirige() ? DE_QUEM_DIRIGE : ABAS;
  const estreita = !sem && !largo && !caminho.startsWith('/frete'); // no celular o Frete não tem o topo nem o menu
  // A tela fica sempre no mesmo lugar da árvore: se a moldura muda (Entrar não tem menu, o celular virou de lado), ela não
  // é montada de novo e não perde o que a pessoa preencheu.
  return (
    <View style={sem ? e.conteudo : largo ? e.painel : e.casca}>
      {!sem && largo ? <Lado marca={marca} /> : null}
      {estreita ? (
        <View role="banner" style={e.topo}>
          <Link href="/inicio" asChild>
            <Pressable role="link" aria-label={`${MARCA.nome}, Início`} style={e.marca}>
              <Image source={MARCA.claro} style={e.simbolo} aria-hidden accessible={false} />
              <Text style={e.nomeMarca}>{MARCA.linhas}</Text>
            </Pressable>
          </Link>
        </View>
      ) : null}
      <View role="main" style={!sem && largo ? e.folha : e.conteudo} {...(!sem && largo ? ({ dataSet: { folha: '' } } as object) : null)}>
        {children}
      </View>
      {estreita ? (
        <View role="navigation" aria-label="Menu" style={e.menuBaixo}>
          {abas.map(([href, nome, icone, caminhos]) => {
            const aqui = caminhos.includes(caminho);
            return (
              <Link key={nome} href={href} asChild>
                <Pressable role="link" aria-current={aqui ? 'page' : undefined} style={StyleSheet.flatten([e.aba, aqui && e.abaAqui])}>
                  <Icone nome={icone} tamanho={26} cor={aqui ? cor.acao : cor.tinta2} />
                  <Text style={[e.nomeAba, aqui && e.nomeAbaAqui]}>{nome}</Text>
                </Pressable>
              </Link>
            );
          })}
        </View>
      ) : null}
    </View>
  );
}

const e = StyleSheet.create({
  painel: { flex: 1, flexDirection: 'row', backgroundColor: cor.lado },
  folha: { flex: 1, minWidth: 0, margin: 12, marginLeft: 0, borderRadius: raio.placa, overflow: 'hidden', backgroundColor: cor.placa },
  casca: { flex: 1, backgroundColor: cor.fundo },
  topo: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 4, backgroundColor: cor.marca },
  marca: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: alvo.minimo },
  simbolo: { width: 34, height: 34 },
  nomeMarca: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 19, lineHeight: 21, color: cor.sobreMarca },
  conteudo: { flex: 1, minWidth: 0 },
  menuBaixo: { flexDirection: 'row', backgroundColor: cor.placa, paddingHorizontal: 8, paddingVertical: 6, borderTopWidth: 1, borderTopColor: cor.linha },
  aba: { flex: 1, minHeight: 60, alignItems: 'center', justifyContent: 'center', gap: 2, borderRadius: raio.campo },
  abaAqui: { backgroundColor: cor.acaoFundo },
  nomeAba: { fontFamily: letra.texto, fontSize: 15, lineHeight: 17, color: cor.tinta2 },
  nomeAbaAqui: { color: cor.acao, fontWeight: '700' },
});
