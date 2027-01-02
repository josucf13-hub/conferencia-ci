// As peças das telas do Nota Fácil Caminhoneiro, as do protótipo aprovado (design/prototipos/base.css e telas/emissor.js do
// branch de marcas): tela, título, voltar, placa, selo, linha de Nota, linha de cadastro, dados e botões.
// Medidas de design/DESIGN.md: margem 16 (32 no computador), placa 20 por dentro, 20 (24) entre placas.
import { Link, type Href } from 'expo-router';
import { createElement, Children, isValidElement, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { Animated, Easing, Platform, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View, type GestureResponderEvent, type StyleProp, type TextStyle } from 'react-native';

import { data, diaMes, placa, real } from './formatos';
import { Icone } from './icone';
import type { NomeIcone } from './icones';
import { ALTURA_DO_OUVIR, Ouvir } from './ouvir';
import { alvo, anima, atraso, cor, espaco, letra, move, raio, tamanho } from './tema';

/** A partir daqui o menu vai para o lado e a tela usa duas colunas. */
export const LARGO = 960;
/** Até aqui o menu do lado fica só com os ícones. */
export const RECOLHE = 1180;
export const useLargo = () => useWindowDimensions().width >= LARGO;

export { data, dataHora, diaMes, documento, real } from './formatos';

/** `estreita`: telas de formulário, que no computador ficam numa coluna de leitura. */
/** `rodape`: a barra que fica parada embaixo, acima do menu, no celular. */
export function Tela({ children, estreita, rodape }: { children: ReactNode; estreita?: boolean; rodape?: ReactNode }) {
  const largo = useLargo();
  const tela = (
    <ScrollView style={e.fundo} contentContainerStyle={[e.tela, largo && e.telaLarga, estreita && e.telaEstreita]} keyboardShouldPersistTaps="handled">
      {children}
    </ScrollView>
  );
  return rodape ? (
    <View style={{ flex: 1 }}>
      {tela}
      <View style={e.rodape}>{rodape}</View>
    </View>
  ) : (
    tela
  );
}

/** Duas colunas no computador; uma no celular. `inverte`: a que vem antes no celular fica à direita no computador. */
export function Duas({ children, inverte }: { children: ReactNode; inverte?: boolean }) {
  return <View style={[e.pilha, useLargo() && [e.duas, inverte && { flexDirection: 'row-reverse' }]]}>{children}</View>;
}

/** `alta`: vai até o fim da coluna ao lado, para o que fica preso no alto ter por onde andar. */
export function Coluna({ children, estreita, alta }: { children: ReactNode; estreita?: boolean; alta?: boolean }) {
  return <View style={[e.pilha, useLargo() && (estreita ? e.colunaEstreita : e.colunaLarga), alta && e.colunaAlta]}>{children}</View>;
}

export function Titulo({ children, viva }: { children: ReactNode; viva?: boolean }) {
  const largo = useLargo();
  // O headline do DESIGN.md cresce com a tela: uns 40 px a partir de 960, 30 no celular.
  return (
    <Text role="heading" aria-level={1} style={[e.titulo, largo && e.tituloLargo, viva && e.sobreMarca]}>
      {children}
    </Text>
  );
}

/** O título e o Ouvir, sempre no canto de cima, à direita. O título curto fica no meio da altura do botão; o comprido desce sozinho. */
export function ComOuvir({ fala, nome, viva, children }: { fala?: string; nome?: string; viva?: boolean; children: ReactNode }) {
  return (
    <View style={e.comOuvir}>
      <View style={[e.encolhe, fala ? e.aoLadoDoOuvir : null]}>{children}</View>
      {fala ? <Ouvir texto={fala} nome={nome} viva={viva} /> : null}
    </View>
  );
}

/** O topo da tela: o título, a frase embaixo e, com `fala`, o Ouvir ao lado. */
export function Chamada({ titulo, sub, fala, viva, children }: { titulo: string; sub?: string; fala?: string; viva?: boolean; children?: ReactNode }) {
  return (
    <View style={e.chamada}>
      <ComOuvir fala={fala}>
        <Titulo viva={viva}>{titulo}</Titulo>
      </ComOuvir>
      {sub ? <Texto viva={viva}>{sub}</Texto> : null}
      {children}
    </View>
  );
}

export function Texto({ children, apoio, viva }: { children: ReactNode; apoio?: boolean; viva?: boolean }) {
  return <Text style={[e.texto, apoio && e.tinta2, viva && e.sobreMarca, viva && apoio && { opacity: 0.86 }]}>{children}</Text>;
}

/** `acao`: volta para a tela que ficou aberta por baixo, com o que ela já tem. */
export function Voltar({ href, texto, acao }: { href: Href; texto: string; acao?: () => void }) {
  const largo = useLargo();
  if (largo && href === '/eu') return null; // o menu do lado já leva
  const linha = (
    <Pressable role="link" style={e.voltar} onPress={acao}>
      <Icone nome="arrow-left" tamanho={20} cor={cor.acao} />
      <Text style={e.textoVoltar}>{texto}</Text>
    </Pressable>
  );
  return acao ? linha : <Link href={href} asChild>{linha}</Link>;
}

/** Placa: o cartão plano, sem sombra. `viva` é a do topo da tela, na cor da marca. */
/** `fala`: o que o Ouvir da placa lê, em frase curta. */
/** `nivel`: 3 na placa que é uma linha do assunto de outra. `ouvir`: de que placa é o Ouvir, quando há várias iguais. */
export function Placa({ titulo, viva, ao_lado, fala, ouvir, nivel = 2, children }: { titulo?: string; viva?: boolean; ao_lado?: ReactNode; fala?: string; ouvir?: string; nivel?: 2 | 3; children?: ReactNode }) {
  const cabeca = (
    <Text role="heading" aria-level={nivel} style={[e.tituloPlaca, viva && e.tituloViva, fala && /\S{13}/.test(titulo ?? '') && e.tituloComprido, viva && e.sobreMarca]}>
      {titulo}
    </Text>
  );
  return (
    <View style={[e.placa, viva && e.placaViva]} {...({ dataSet: viva ? { viva: '' } : {} } as object)}>
      {titulo && fala ? <ComOuvir fala={fala} nome={ouvir} viva={viva}>{cabeca}</ComOuvir> : null}
      {titulo && !fala ? (
        <View style={e.entre}>
          {cabeca}
          {ao_lado}
        </View>
      ) : null}
      {children}
    </View>
  );
}

export type Tom = 'ok' | 'aviso' | 'erro' | 'info' | 'neutro';
const TOM: Record<Tom, [string, string, NomeIcone]> = {
  ok: [cor.okFundo, cor.ok, 'circle-check'],
  aviso: [cor.avisoFundo, cor.aviso, 'hourglass'],
  erro: [cor.erroFundo, cor.erro, 'octagon-alert'],
  info: [cor.infoFundo, cor.info, 'info'],
  neutro: [cor.placa2, cor.tinta, 'flag'],
};

/** Estado leva cor, ícone e palavra (a regra dos três sinais). */
export function Selo({ texto, tom, icone }: { texto: string; tom: Tom; icone?: NomeIcone }) {
  const [fundo, tinta, padrao] = TOM[tom];
  return (
    <View style={[e.selo, { backgroundColor: fundo }]}>
      <Icone nome={icone ?? padrao} tamanho={18} cor={tinta} />
      <Text style={[e.textoSelo, { color: tinta }]}>{texto}</Text>
    </View>
  );
}

// Situações de rota.emissor.situacao, com as palavras do app.
const DA_NOTA: Record<string, [Tom, NomeIcone?]> = {
  Rascunho: ['aviso', 'pencil'],
  'Pronta para emitir': ['info', 'circle-dashed'],
  Emitindo: ['info', 'hourglass'],
  Autorizada: ['ok'],
  'Só CT-e autorizado': ['aviso'],
  'Falta guardar o MDF-e': ['aviso'],
  'CT-e autorizado': ['ok'],
  Rejeitada: ['erro'],
  'Falta um CT-e': ['erro'],
  'Feita na Nota Fiscal Fácil': ['info', 'files'],
  Cancelada: ['neutro', 'ban'],
  Encerrada: ['neutro', 'flag'],
};
/** Rejeitada é o nome no servidor e no Desk; na tela a palavra é a do desenho aprovado. */
export const palavraDa = (situacao: string, evento?: string | null) =>
  situacao === 'Emitindo' && evento ? (DO_EVENTO[evento] ?? 'Enviando') : situacao === 'Rejeitada' ? 'Recusada' : situacao;

// Emitindo também é a situação enquanto um evento espera a resposta: o selo diz o que foi pedido.
const DO_EVENTO: Record<string, string> = { Encerrar: 'Encerrando', Cancelar: 'Cancelando' };
export function SeloDaNota({ situacao, evento }: { situacao: string; evento?: string | null }) {
  const [tom, icone] = DA_NOTA[situacao] ?? ['neutro'];
  return <Selo texto={palavraDa(situacao, evento)} tom={tom} icone={icone} />;
}

// Situações do Frete, da Viagem, da Carga e da Candidatura (rota/frete/doctype), com as palavras do servidor.
const DO_FRETE: Record<string, [Tom, NomeIcone?]> = {
  Convidado: ['aviso'], Contratado: ['info', 'file-check'], 'Em execução': ['info', 'truck'], 'Cancelamento pendente': ['aviso'], Concluído: ['ok'], Cancelado: ['neutro', 'ban'],
  'A atribuir': ['aviso'], 'Aguardando Motorista': ['aviso'], Atribuída: ['info', 'user'], Subcontratada: ['neutro', 'users'], 'A caminho da coleta': ['info', 'truck'], 'Na coleta': ['info', 'map-pin'],
  Carregado: ['info', 'package'], 'Em trânsito': ['info', 'truck'], 'Na entrega': ['info', 'map-pin'], Interrompida: ['erro'], Entregue: ['ok'], Cancelada: ['neutro', 'ban'],
  Rascunho: ['aviso', 'pencil'], Publicada: ['info', 'package'], Pausada: ['aviso', 'octagon-alert'], 'Parcialmente contratada': ['info', 'users'], Contratada: ['ok'], Encerrada: ['neutro', 'flag'], Vencida: ['neutro', 'timer'],
  Pendente: ['neutro', 'circle-dashed'], Chegou: ['info', 'map-pin'], Concluída: ['ok'], 'Concluída com ressalva': ['aviso', 'triangle-alert'],
  Enviada: ['aviso', 'send'], Escolhida: ['ok'], Recusada: ['neutro', 'x'], Retirada: ['neutro', 'ban'],
};
export function SeloDoFrete({ situacao }: { situacao: string }) {
  const [tom, icone] = DO_FRETE[situacao] ?? ['neutro'];
  return <Selo texto={situacao} tom={tom} icone={icone} />;
}

/** A situação dita em uma frase, com a cor e o ícone dela. `viva`: o leitor de tela lê de novo quando muda. */
export function Situacao({ situacao, texto, viva }: { situacao: string; texto: string; viva?: boolean }) {
  const [tom, icone] = DO_FRETE[situacao] ?? ['neutro'];
  const [, tinta, padrao] = TOM[tom];
  return (
    <View style={e.situacao}>
      <Icone nome={icone ?? padrao} tamanho={24} cor={tinta} />
      <Text role={viva ? 'status' : undefined} aria-live={viva ? 'polite' : undefined} style={[e.forte, e.encolhe]}>{texto}</Text>
    </View>
  );
}

/** O valor em dinheiro: a maior coisa da tela (DESIGN.md). `naLista`: um por linha, menor, para caber na coluna. */
export function Valor({ children, viva, naLista }: { children: ReactNode; viva?: boolean; naLista?: boolean }) {
  const largo = useLargo();
  const [fontSize, coluna] = largo ? [50, 500] : [tamanho.valor, 374]; // `coluna`: a mais estreita, dividida pela largura média do número
  const cabe = Math.min(fontSize, Math.floor(coluna / String(children).length)); // "R$ 71.200,00" não quebra no meio
  return <Text style={[e.valor, !naLista && { fontSize: cabe, lineHeight: cabe + 4 }, viva && e.sobreMarca]}>{children}</Text>;
}

/** Lista sem nada: o que aparece aqui e, com `children`, o que fazer agora. */
export function Vazio({ titulo, texto, children }: { titulo: string; texto?: string; children?: ReactNode }) {
  return (
    <Placa titulo={titulo}>
      {texto ? <Texto>{texto}</Texto> : null}
      {children}
    </Placa>
  );
}

/** A situação na lista. Terminada no CT-e, ela não é a mesma da que ainda espera o MDF-e. */
const situacaoDa = (n: ResumoDaNota) => (n.mdfe_dela === 'falta' ? 'Falta guardar o MDF-e' : n.mdfe_dela ? 'CT-e autorizado' : n.falta_cte ? 'Falta um CT-e' : n.situacao);

/** As linhas de uma placa, separadas por um fio. `justa`: para um índice comprido caber na tela. */
export function Lista({ children, justa }: { children: ReactNode; justa?: boolean }) {
  const itens = Children.toArray(children); // junta as listas de dentro: cada linha é um item, com a divisória dela
  return (
    <View role="list">
      {itens.map((filho, i) => (
        // A chave é a do item: quando um sai ou entra, o que está digitado nos outros fica.
        <View key={isValidElement(filho) ? filho.key : i} role="listitem" style={[e.item, justa && e.justo, i > 0 && e.fio, i === 0 && e.primeiro, i === itens.length - 1 && e.ultimo]}>
          {filho}
        </View>
      ))}
    </View>
  );
}

export type ResumoDaNota = {
  name: string;
  situacao: string;
  evento_pedido?: string | null;
  falta_cte?: boolean; // saiu o CT-e de uma entrega e o de outra não, sem recusa da SEFAZ
  origem_municipio: string | null;
  destino_municipio: string | null;
  criada?: string;
  valor_frete?: number | null;
  remetente?: string | null;
  preparo?: string | null;
  mdfe_dela?: 'falta' | 'guardado' | null; // o subcontratado que terminou no CT-e
  correcao?: 'Substituto' | 'Complementar' | null; // só o documento que corrige outro CT-e
  documentos: { tipo: string; situacao: string; numero?: number | null }[];
  placa?: string | null; // a do momento da emissão
};

/** O que `rota.emissor.notas.listar` devolve: a contagem e a soma são do mês inteiro; as Notas vêm de 30 em 30. */
export type ListaDeNotas = {
  notas: ResumoDaNota[];
  quantas: number;
  autorizadas: number;
  valor_autorizado: number;
  achadas: number;
  por_situacao: Record<'autorizadas' | 'rascunhos' | 'recusadas' | 'encerradas' | 'canceladas' | 'na_nff', number>;
};

export const rotaDa = (n: Record<string, unknown>) =>
  n.origem_municipio && n.destino_municipio ? `${n.origem_municipio} para ${n.destino_municipio}`
    : n.origem_municipio ? `De ${n.origem_municipio}, sem destino`
      : n.destino_municipio ? `Para ${n.destino_municipio}, sem origem`
        : 'Sem origem nem destino';

// As colunas da lista no computador: Trajeto, Remetente, CT-e, Situação, Data e Valor do frete. Com o menu recolhido
// (até 1180 px) o CT-e some.
const COLUNA = {
  trajeto: { flex: 3, minWidth: 0 }, quem: { flex: 2, minWidth: 0 }, cte: { width: 104 }, situacao: { width: 206 }, data: { width: 56 }, valor: { width: 148, textAlign: 'right' },
} as const;
export const useRecolhido = () => useWindowDimensions().width <= RECOLHE;

/** O nome das colunas de uma lista que no computador vira tabela: some do leitor de tela, porque cada linha já diz tudo. */
export function Colunas({ de }: { de: readonly (readonly [string, StyleProp<TextStyle>])[] }) {
  return (
    <View style={[e.linhaTabela, { paddingBottom: 10 }]} aria-hidden>
      {de.map(([nome, medida], i) => <Text key={i} style={[e.apoio, e.cabecaTabela, medida]}>{nome}</Text>)}
    </View>
  );
}

export function TabelaDeNotas({ notas }: { notas: ResumoDaNota[] }) {
  const semCte = useRecolhido();
  return (
    <View>
      <View style={[e.linhaTabela, { paddingBottom: 10 }]} aria-hidden>
        {([['trajeto', 'Trajeto'], ['quem', 'Remetente'], ['cte', 'CT-e'], ['situacao', 'Situação'], ['data', 'Data'], ['valor', 'Valor do frete']] as const)
          .filter(([c]) => c !== 'cte' || !semCte)
          .map(([c, t]) => <Text key={c} style={[e.apoio, e.cabecaTabela, COLUNA[c]]}>{t}</Text>)}
      </View>
      <View role="list">
        {notas.map((n) => <View key={n.name} role="listitem"><LinhaNota nota={n} tabela /></View>)}
      </View>
    </View>
  );
}

/** Como preparada.foi_ao_autorizador, no servidor: Rejeitado ou só reservado não saiu, e a Nota preparada ainda volta à Empresa. */
export const foiAoAutorizador = (n: { situacao?: string; documentos: { situacao: string }[] }) =>
  n.situacao === 'Emitindo' || n.documentos.some((d) => !['Reservado', 'Rejeitado'].includes(d.situacao));

/** Um MDF-e da viagem já saiu: os das outras UFs repetem o caminhão, quem paga e a conta (JA_NO_MDFE, no servidor). */
export const mdfeSaiu = (n: { documentos: { tipo: string; situacao: string }[] }) =>
  n.documentos.some((d) => d.tipo === 'MDF-e' && ['Enviado', 'Autorizado', 'Encerrado'].includes(d.situacao));

/** Os cartões de LinhaNota, um embaixo do outro. Com título, ele fica fora dos cartões. */
export function CartoesDeNota({ titulo, sub, ao_lado, children }: { titulo?: string; sub?: string; ao_lado?: ReactNode; children: ReactNode }) {
  return (
    <View style={e.cartoes}>
      {titulo ? (
        <View style={e.entre}>
          <Text role="heading" aria-level={2} style={e.tituloPlaca}>{titulo}</Text>
          {ao_lado}
        </View>
      ) : null}
      {sub ? <Texto apoio>{sub}</Texto> : null}
      {Children.count(children) ? <View role="list" style={e.cartoes}>{Children.map(children, (c) => <View role="listitem">{c}</View>)}</View> : null}
    </View>
  );
}

/** Uma Nota da lista. No celular, um cartão que é um link só; no computador, `tabela`. `obs`: o que não pode encurtar. `href`: quando não é a tela da Nota. */
export function LinhaNota({ nota: n, tabela, obs, href }: { nota: ResumoDaNota; tabela?: boolean; obs?: string; href?: Href }) {
  const semCte = useRecolhido();
  const corrige = n.correcao ? `CT-e ${n.correcao.toLowerCase()}` : '';
  const dia = n.criada ? diaMes(n.criada) : '';
  const valor = n.valor_frete ? real(n.valor_frete) : '';
  const nome = [`${rotaDa(n)}: ${palavraDa(situacaoDa(n), n.evento_pedido)}`, valor, [corrige, n.remetente, dia].filter(Boolean).join(', '), obs].filter(Boolean).join('. ');
  // A Nota preparada pela Empresa (#88), enquanto nada saiu, abre na tela dela.
  const destino: Href = href ?? { pathname: n.preparo && !foiAoAutorizador(n) ? '/preparada' : '/nota', params: { nome: n.name } };
  const selo = <SeloDaNota situacao={situacaoDa(n)} evento={n.evento_pedido} />;
  return (
    <Link href={destino} asChild>
      <Pressable role="link" aria-label={nome} style={tabela ? undefined : e.cartao} {...({ dataSet: tabela ? { linha: '' } : { cartao: '' } } as object)}>
        {tabela ? (
          <View style={[e.linhaTabela, e.linhaDaTabela]}>
            <View style={COLUNA.trajeto}>
              {/* Uma cidade por linha: o nome não quebra no meio. */}
              <Text style={e.forte}>{rotaDa(n).replace(' para ', '\npara ')}</Text>
              {corrige || n.placa ? <Text style={e.apoio}>{corrige || placa(n.placa)}</Text> : null}
            </View>
            <Text style={[e.texto, COLUNA.quem]} numberOfLines={2}>{n.remetente ?? ''}</Text>
            {semCte ? null : <Text style={[e.apoio, e.numero, COLUNA.cte]}>{n.documentos.find((d) => d.tipo === 'CT-e' && d.numero)?.numero ?? (n.documentos.some((d) => d.tipo === 'NFS-e') ? 'NFS-e' : 'Sem número')}</Text>}
            <View style={COLUNA.situacao}>{selo}</View>
            <Text style={[e.apoio, e.numero, COLUNA.data]}>{dia}</Text>
            <Text style={[e.forte, e.numero, COLUNA.valor]}>{valor}</Text>
          </View>
        ) : (
          <>
            <View style={e.dentroDoCartao}>
              {selo}
              {corrige ? <Text style={e.apoio}>{corrige}</Text> : null}
              <View>
                {[n.origem_municipio || 'Sem origem', n.destino_municipio || 'Sem destino'].map((cidade, i) => (
                  <View key={i} style={e.ponto}>
                    <View style={e.trilhoDoCartao}>
                      <View style={[e.bolaDoCartao, i === 1 && { backgroundColor: cor.tinta }]} />
                      {i === 0 ? <View style={e.tracoDoCartao} /> : null}
                    </View>
                    <Text style={[e.forte, e.encolhe, i === 0 && { paddingBottom: 4 }]}>{cidade}</Text>
                  </View>
                ))}
              </View>
              {valor ? <Text style={e.valorDoCartao}>{valor}</Text> : null}
              {n.remetente || dia ? (
                <View style={e.peDoCartao}>
                  <Text style={[e.apoio, { flexShrink: 1, minWidth: 0 }]} numberOfLines={1}>{n.remetente ?? ''}</Text>
                  {dia ? <Text style={[e.apoio, e.numero]}>{dia}</Text> : null}
                </View>
              ) : null}
              {obs ? <Text style={e.apoio}>{obs}</Text> : null}
            </View>
            <Icone nome="chevron-right" cor={cor.tinta2} />
          </>
        )}
      </Pressable>
    </Link>
  );
}

/** Um passo do cadastro ou de Eu: ícone, título, uma linha de apoio e a seta. */
/** Com `acao` no lugar de `href`, a linha é um botão: o nome é o título e a linha de apoio o descreve. */
/** `push`: como em BotaoLink. `atual`: a linha aberta ao lado, no computador. */
export function LinhaLink({ icone, titulo, sub, href, acao, tom, selo, push, atual }: { icone?: NomeIcone; titulo: string; sub?: ReactNode; href?: Href; acao?: () => void; tom?: Tom; selo?: ReactNode; push?: boolean; atual?: boolean }) {
  const [fundo, tinta] = tom ? TOM[tom] : [cor.placa2, cor.tinta];
  const id = useId();
  const cabeIcone = useWindowDimensions().width >= 280; // com a letra dobrada, o espaço é do texto
  const botao = acao ? { onPress: acao, 'aria-label': titulo, accessibilityHint: typeof sub === 'string' ? sub : undefined, 'aria-describedby': sub ? id : undefined } : {};
  const linha = (
    <Pressable role={acao ? 'button' : 'link'} aria-current={atual ? 'page' : undefined} style={atual ? { ...e.linhaLink, ...e.linhaAtual } : e.linhaLink} {...botao}>
      {icone && cabeIcone ? (
        <View style={[e.icone, { backgroundColor: fundo }]}>
          <Icone nome={icone} cor={tinta} />
        </View>
      ) : null}
      <View style={e.encolhe}>
        <Text style={e.forte}>{inteiro(titulo)}</Text>
        {sub ? <Text nativeID={id} style={e.apoio}>{sub}</Text> : null}
        {selo ? <View style={e.seloDaLinha}>{selo}</View> : null}
      </View>
      <Icone nome="chevron-right" cor={cor.tinta2} />
    </Pressable>
  );
  return href ? (
    <Link href={href} asChild push={push}>
      {linha}
    </Link>
  ) : (
    linha
  );
}

/** Uma resposta da busca, embaixo do campo: menor que o rótulo dele, com o código em destaque e um fio entre uma e outra. */
export function Achado({ icone, codigo, texto, sub, acao }: { icone: NomeIcone; codigo?: string; texto: string; sub?: string; acao: () => void }) {
  return (
    <Pressable role="button" aria-label={[codigo, texto].filter(Boolean).join(' ')} accessibilityHint={sub} style={[e.achado, e.fio]} onPress={acao}>
      <Icone nome={icone} cor={cor.tinta2} />
      <View style={e.encolhe}>
        <Text style={[e.apoio, { color: cor.tinta }]}>
          {codigo ? <Text style={{ fontWeight: '700' }}>{codigo} </Text> : null}
          {texto}
        </Text>
        {sub ? <Text style={[e.apoio, { fontSize: tamanho.rotulo, lineHeight: 20 }]}>{sub}</Text> : null}
      </View>
    </Pressable>
  );
}

/** "CT-e" e "MDF-e" não quebram no hífen (U+2060, sem largura), e "de", "do" e "da" descem com a palavra seguinte. Só no texto que tem o aria-label à parte. */
export const inteiro = (texto: string) => texto.replace(/-e\b/g, '-\u2060e').replace(/ (d[eoa]) /g, ' $1\u00a0');

/** O e-mail comprido quebra depois do @, e não no meio do endereço. Com <wbr>, e não um caractere invisível, que iria junto na cópia. */
export function comQuebra(texto: string) {
  const arroba = texto.indexOf('@') + 1;
  // No app instalado não há <wbr>: o texto quebra sozinho.
  return arroba && Platform.OS === 'web' ? <>{texto.slice(0, arroba)}{createElement('wbr')}{texto.slice(arroba)}</> : texto;
}

export type Ponto = { nome: string; sub?: string };
/** O trecho da viagem: os dois pontos ligados (a Rota do DESIGN.md). Na placa viva, na cor sobre a marca. */
export function Trajeto({ de, para, viva }: { de: Ponto; para: Ponto; viva?: boolean }) {
  const tinta = viva ? cor.sobreMarca : cor.tinta;
  return (
    <View role="list" aria-label={`De ${de.nome} para ${para.nome}`}>
      {[de, para].map((p, i) => (
        <View key={i} role="listitem" style={e.ponto}>
          <View style={e.trilho}>
            <View style={[e.bola, { borderColor: tinta }, i === 1 && { backgroundColor: tinta }]} />
            {i === 0 ? <View style={[e.traco, { backgroundColor: tinta }]} /> : null}
          </View>
          <View style={[e.encolhe, i === 0 && { paddingBottom: 16 }]}>
            <Text style={[e.forte, viva && e.sobreMarca]}>{p.nome}</Text>
            {p.sub ? <Text style={[e.apoio, viva && e.sobreMarca]}>{p.sub}</Text> : null}
          </View>
        </View>
      ))}
    </View>
  );
}

export type Passo = { titulo: string; sub?: string; estado: 'feito' | 'agora' | 'depois'; desfez?: boolean }; // desfez: um cancelamento não leva o sinal de certo
/** O que já aconteceu, o que acontece agora e o que vem: ponto cheio, ponto com halo e anel vazio. */
/** No computador, com até quatro passos, ela fica deitada. */
export function LinhaDoTempo({ passos, deitada }: { passos: Passo[]; deitada?: boolean }) {
  if (deitada && passos.length <= 4)
    return (
      <View role="list" style={{ flexDirection: 'row' }}>
        {passos.map((p, i) => (
          <View key={i} role="listitem" aria-current={p.estado === 'agora' ? 'step' : undefined} style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', height: 28 }}>
              <View style={[e.marcaPasso, p.estado === 'feito' ? e.passoFeito : p.estado === 'agora' ? e.passoAgora : null, p.desfez && e.passoDesfez]}>
                {p.estado === 'feito' ? <Icone nome={p.desfez ? 'x' : 'check'} tamanho={16} cor={p.desfez ? cor.placa : cor.sobreOk} /> : null}
              </View>
              {i === passos.length - 1 ? null : <View style={[{ flex: 1, height: 2, backgroundColor: cor.linha }, p.estado === 'feito' && { backgroundColor: cor.ok }]} />}
            </View>
            <View style={{ paddingTop: 8, paddingRight: 12 }}>
              <Text style={e.forte}>{p.titulo}</Text>
              {p.sub ? <Text style={e.apoio}>{p.sub}</Text> : null}
            </View>
          </View>
        ))}
      </View>
    );
  return (
    <View role="list">
      {passos.map((p, i) => {
        const ultimo = i === passos.length - 1;
        return (
          <View key={i} role="listitem" aria-current={p.estado === 'agora' ? 'step' : undefined} style={e.passo}>
            <View style={e.colunaPasso}>
              <View style={[e.marcaPasso, p.estado === 'feito' ? e.passoFeito : p.estado === 'agora' ? e.passoAgora : null, p.desfez && e.passoDesfez]}>
                {p.estado === 'feito' ? <Icone nome={p.desfez ? 'x' : 'check'} tamanho={16} cor={p.desfez ? cor.placa : cor.sobreOk} /> : null}
              </View>
              {ultimo ? null : <View style={[e.fioPasso, p.estado === 'feito' && { backgroundColor: cor.ok }]} />}
            </View>
            <View style={[e.encolhe, { paddingTop: 3 }, !ultimo && { paddingBottom: 20 }]}>
              <Text style={e.forte}>{p.titulo}</Text>
              {p.sub ? <Text style={[e.texto, e.tinta2]}>{p.sub}</Text> : null}
            </View>
          </View>
        );
      })}
    </View>
  );
}

/** Um passo com o número na bolinha: o que fazer, na ordem. */
export function PassoNumerado({ numero, titulo, sub, children }: { numero: number; titulo: string; sub?: string; children?: ReactNode }) {
  return (
    <View style={e.passoNumerado}>
      <View style={e.numeroPasso} aria-hidden>
        <Text style={[e.forte, { color: cor.acao }]}>{numero}</Text>
      </View>
      <View style={[e.encolhe, { flex: 1, gap: 8, paddingTop: 8 }]}>
        <Text style={e.forte}>{titulo}</Text>
        {sub ? <Text style={e.apoio}>{sub}</Text> : null}
        {children}
      </View>
    </View>
  );
}

/** Lista curta do que dá (ícone de certo) ou do que não dá para fazer. */
export function Lembretes({ itens, nao }: { itens: string[]; nao?: boolean }) {
  return (
    <View role="list" style={{ gap: 10 }}>
      {itens.map((t) => (
        <View key={t} role="listitem" style={e.lembrete}>
          <View style={{ paddingTop: 2 }}>
            <Icone nome={nao ? 'x' : 'check'} tamanho={22} cor={nao ? cor.erro : cor.ok} />
          </View>
          <Text style={[e.texto, e.encolhe]}>{t}</Text>
        </View>
      ))}
    </View>
  );
}

/** Texto que se abre no toque, com a seta. `nivel`: quando o texto é também o título de uma parte da tela, quem navega por títulos o acha. */
export function Recolhido({ titulo, aberto = false, nivel, children }: { titulo: string; aberto?: boolean; nivel?: 2 | 3; children: ReactNode }) {
  const [abertoAgora, setAberto] = useState(aberto);
  return (
    <View style={{ gap: 14 }}>
      <View {...(nivel ? { role: 'heading', 'aria-level': nivel } : {})}>
      <Pressable role="button" aria-label={titulo} aria-expanded={abertoAgora} onPress={() => setAberto(!abertoAgora)} style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: alvo.minimo }}>
        <Text style={[e.forte, { flexShrink: 1, color: cor.acao }]}>{titulo}</Text>
        <View style={abertoAgora ? { transform: [{ rotate: '180deg' }] } : null}>
          <Icone nome="chevron-down" cor={cor.acao} />
        </View>
      </Pressable>
      </View>
      {abertoAgora ? children : null}
    </View>
  );
}

/** Rótulo e valor, um por linha. */
/** `chegam`: uma linha atrás da outra, quando o app acabou de ler. */
export function Dados({ linhas, chegam }: { linhas: [string, string][]; chegam?: boolean }) {
  return (
    <View>
      {linhas.map(([rotulo, valor], i) => (
        <View key={`${rotulo}-${i}`} style={[e.dado, chegam && [anima.chega, atraso(i * 60)]]}>
          <Text style={[e.texto, e.tinta2, e.rotuloDado]}>{rotulo}</Text>
          <Text style={[e.forte, e.valorDado, String(valor ?? '').length <= 18 && e.valorCurto]}>{valor}</Text>
        </View>
      ))}
    </View>
  );
}

/** Botão que leva a outra tela. `viva` é o principal da placa viva. */
/** `push`: abre uma tela nova mesmo quando o destino é esta mesma rota (de uma Nota para outra). */
export function BotaoLink({ href, texto, viva, secundario, push, icone }: { href: Href; texto: string; viva?: boolean; secundario?: boolean; push?: boolean; icone?: NomeIcone }) {
  const [caixa, letreiro, tinta] = viva ? ['botaoViva', 'textoViva', cor.sobreAcento] : secundario ? ['botaoSecundario', 'textoSecundario', cor.tinta] : ['botao', 'textoBotao', cor.sobreAcao];
  return (
    <Link href={href} asChild push={push}>
      <Pressable role="link" style={botoes[caixa as 'botao']}>
        {icone ? <Icone nome={icone} tamanho={22} cor={tinta} /> : null}
        <Text style={botoes[letreiro as 'textoBotao']}>{texto}</Text>
      </Pressable>
    </Link>
  );
}

/** Liga e desliga: a chave do protótipo, com a bolinha dentro do trilho. */
export function Chave({ rotulo, ligada, mudar }: { rotulo: string; ligada: boolean; mudar: (v: boolean) => void }) {
  return (
    <Pressable role="switch" aria-checked={ligada} aria-label={rotulo} onPress={() => mudar(!ligada)} style={e.alvoDaChave}>
      <View style={[e.chave, ligada && { backgroundColor: cor.acao, borderColor: cor.acao, alignItems: 'flex-end' }]}>
        <View style={[e.bolinha, ligada && { backgroundColor: cor.sobreAcao }]} />
      </View>
    </Pressable>
  );
}

/** Caixa de marcar: a caixa desenhada (não um caractere), o texto ao lado e o toque na linha inteira. */
export function Marcar({ texto, marcado, mudar }: { texto: string; marcado: boolean; mudar: (v: boolean) => void }) {
  return (
    <Pressable role="checkbox" aria-checked={marcado} aria-label={texto} onPress={() => mudar(!marcado)} style={e.marcar}>
      <View style={[e.caixa, marcado && e.caixaMarcada]}>{marcado ? <Icone nome="check" tamanho={18} cor={cor.sobreAcao} /> : null}</View>
      <Text style={[e.texto, e.encolhe]}>{texto}</Text>
    </Pressable>
  );
}

/** Texto que é link: verde, sublinhado, alvo de 48. `viva`: na placa da cor da marca, centrado. `nome`: o que o leitor de tela diz, com a situação ao lado. */
export function LinkTexto({ href, texto, viva, nome }: { href: Href; texto: string; viva?: boolean; nome?: string }) {
  return (
    <Link href={href} aria-label={nome} style={[e.linkTexto, viva && { alignSelf: 'center', color: cor.sobreMarca }]}>
      {texto}
    </Link>
  );
}

// Só na web: arrastar um pouco o dedo não vira rolagem, que cortaria o aperto. A seleção do letreiro sai em public/index.html.
const SEM_GESTO = Platform.select({ web: { touchAction: 'none' } as object });

/**
 * Segurar por 1 segundo (o `segura` do protótipo): para o evento que não se desfaz, como o Descarreguei. O dedo, o
 * mouse e o teclado (Enter ou espaço) seguram; soltar antes desiste. O leitor de tela ativa direto, sem segurar: no
 * aparelho pela ação `activate`, na web pelo clique que chega sem aperto antes (o da tecnologia assistiva).
 */
export function Segurar({ texto, ajuda, acao, secundario, ocupado: telaOcupada }: { texto: string; ajuda: string; acao: () => unknown; secundario?: boolean; ocupado?: boolean }) {
  const [fase, setFase] = useState<'' | 'segurando' | 'ocupado' | 'cortado'>('');
  const progresso = useRef(new Animated.Value(0)).current;
  const relogio = useRef<ReturnType<typeof setTimeout>>(undefined);
  const apertou = useRef(false); // o clique que vem depois de um aperto não conta: só conta o segurar
  const segurando = useRef(false);
  useEffect(() => () => clearTimeout(relogio.current), []);
  // Com o dedo no botão, a página inteira não se seleciona: no iPhone, o toque longo pode pegar o texto vizinho.
  useEffect(() => {
    const pagina = Platform.OS === 'web' && fase === 'segurando' ? document.documentElement.style : null;
    pagina?.setProperty('-webkit-user-select', 'none');
    return () => void pagina?.removeProperty('-webkit-user-select');
  }, [fase]);

  const ocupado = fase === 'ocupado' || !!telaOcupada;
  const fazer = async () => {
    setFase('ocupado');
    try {
      await acao();
    } finally {
      setFase('');
      progresso.setValue(0);
    }
  };
  const apertar = () => {
    apertou.current = true;
    if (ocupado) return;
    segurando.current = true;
    setFase('segurando');
    Animated.timing(progresso, { toValue: 1, duration: 1000, easing: Easing.linear, useNativeDriver: false }).start();
    relogio.current = setTimeout(() => {
      segurando.current = false;
      fazer();
    }, 1000);
  };
  const soltar = (ev: GestureResponderEvent) => {
    clearTimeout(relogio.current);
    // O dedo que solta desiste; qualquer outro fim foi o sistema (seleção, menu, rolagem, ligação), e a tela avisa.
    const fim = (ev?.nativeEvent as { type?: string } | undefined)?.type;
    const cortado = !!fim && !/^(touchend|mouseup|keyup)$/.test(fim);
    // No aperto cortado, o clique só chega quando o dedo sai da tela: a marca espera por ele, e ele não encerra.
    if (!cortado) setTimeout(() => (apertou.current = false), 0);
    if (!segurando.current) return;
    segurando.current = false;
    progresso.stopAnimation();
    progresso.setValue(0);
    setFase(cortado ? 'cortado' : '');
  };
  const direto = () => {
    if (!ocupado) fazer();
  };
  const [fundo, letreiro] = secundario ? [e.segurarSecundario, e.tinta] : [null, e.sobreAcao];
  return (
    <Pressable
      role="button"
      aria-label={texto}
      aria-busy={fase === 'ocupado'}
      // Sem `disabled`: ele corta o aperto no meio, e soltar o dedo depois da resposta valeria como outro toque.
      aria-disabled={ocupado}
      accessibilityActions={[{ name: 'activate' }]}
      onAccessibilityAction={(ev) => ev.nativeEvent.actionName === 'activate' && direto()}
      onPressIn={apertar}
      onPressOut={soltar}
      onLongPress={() => {}} // com ele, o react-native-web não deixa o menu do toque longo abrir nem cortar o aperto
      onPress={() => (apertou.current ? (apertou.current = false) : direto())}
      style={({ pressed }) => [e.segurar, SEM_GESTO, fundo, ocupado && botoes.ocupado, pressed && { transform: [{ scale: 0.985 }] }]}
    >
      <Animated.View
        style={[e.segurarProgresso, secundario && { backgroundColor: cor.placa2 }, { transform: [{ scaleX: progresso }] }]}
      />
      <Text style={[e.textoSegurar, letreiro, ocupado && botoes.textoOcupado]}>{texto}</Text>
      <Text style={[e.ajudaSegurar, letreiro, ocupado && botoes.textoOcupado]}>
        {fase === 'segurando' ? 'Continue segurando' : fase === 'ocupado' ? 'Enviando' : fase === 'cortado' ? 'O aperto foi cortado. Segure de novo.' : ajuda}
      </Text>
    </Pressable>
  );
}

export function Aviso({ texto, titulo, tom = 'erro', children }: { texto: string; titulo?: string; tom?: 'erro' | 'ok' | 'aviso' | 'info'; children?: ReactNode }) {
  if (!texto) return null;
  const [fundo, tinta, icone] = TOM[tom];
  const letreiro = tom === 'erro' || tom === 'ok' ? tinta : cor.tinta;
  const comprido = texto.length > 120; // a resposta da SEFAZ: o ícone e o fundo já dizem que é erro, e o texto se lê melhor na tinta
  const soLe = texto.startsWith('Este aparelho só lê. Para emitir'); // a recusa de rota/nucleo/aparelho.py, em qualquer tela
  return (
    <View accessible={!children && !soLe} role={tom === 'erro' ? 'alert' : 'status'} aria-live={tom === 'erro' ? 'assertive' : 'polite'} style={[e.aviso, { backgroundColor: fundo }]}>
      <Icone nome={tom === 'aviso' ? 'triangle-alert' : icone} tamanho={22} cor={tinta} />
      <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
        {titulo ? <Text style={[e.forte, { color: letreiro }]}>{titulo}</Text> : null}
        <Text style={[e.textoAviso, { color: comprido ? cor.tinta : letreiro }]}>{texto}</Text>
        {soLe ? <BotaoLink secundario href="/documentos?ver=aparelho" icone="smartphone" texto="Emitir por este aparelho" /> : null}
        {children}
      </View>
    </View>
  );
}

const base = { fontFamily: letra.texto, fontSize: tamanho.texto, lineHeight: 26, color: cor.tinta };

/** Para o Botao de componentes.tsx: o principal (um só por tela) e o secundário, de contorno. */
export const botoes = StyleSheet.create({
  botao: { minHeight: alvo.botao, borderRadius: raio.botao, backgroundColor: cor.acao, paddingHorizontal: 24, paddingVertical: 10, flexDirection: 'row', gap: 10, alignItems: 'center', justifyContent: 'center' },
  textoBotao: { ...base, fontWeight: '700', color: cor.sobreAcao, textAlign: 'center' },
  ocupado: { backgroundColor: cor.placa2, borderWidth: 2, borderColor: cor.linha },
  textoOcupado: { color: cor.tinta2 },
  botaoSecundario: { minHeight: alvo.botao, borderRadius: raio.botao, borderWidth: 2, borderColor: cor.controle, paddingHorizontal: 24, paddingVertical: 10, flexDirection: 'row', gap: 10, alignItems: 'center', justifyContent: 'center' },
  textoSecundario: { ...base, fontWeight: '700', textAlign: 'center' },
  // Na placa viva o principal usa o acento (menta clara), como no protótipo.
  botaoViva: { minHeight: alvo.botao, borderRadius: raio.botao, backgroundColor: cor.acento, paddingHorizontal: 24, paddingVertical: 10, flexDirection: 'row', gap: 10, alignItems: 'center', justifyContent: 'center' },
  textoViva: { ...base, fontWeight: '700', color: cor.sobreAcento, textAlign: 'center' },
  // A ação que não espera: socorro. Vermelho cheio, no tamanho da ação de estrada.
  botaoPerigo: { flexGrow: 1, minHeight: alvo.estrada, borderRadius: raio.botao, backgroundColor: cor.erro, paddingHorizontal: 24, paddingVertical: 10, flexDirection: 'row', gap: 10, alignItems: 'center', justifyContent: 'center' },
  textoPerigo: { ...base, fontWeight: '700', color: cor.sobreErro, textAlign: 'center' },
  // Campo de texto, com o rótulo em cima (componentes.tsx).
  campo: { gap: 6 },
  rotulo: { ...base, fontWeight: '700' },
  entrada: { ...base, minHeight: alvo.botao, backgroundColor: cor.placa, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, paddingHorizontal: 16, paddingVertical: 12 },
  texto: base,
  opcao: { minHeight: alvo.minimo, borderRadius: raio.campo, borderWidth: 2, borderColor: cor.controle, padding: 16, justifyContent: 'center' },
  marcada: { backgroundColor: cor.acaoFundo, borderColor: cor.acao, borderWidth: 3, padding: 15 },
});

/** Para a Escolha de componentes.tsx, que lê `rotulo` no título e `texto` na opção. */
export const daEscolha = { ...botoes, campo: { gap: 8 } };

export const e = StyleSheet.create({
  fundo: { flex: 1, backgroundColor: cor.fundo },
  tela: { width: '100%', maxWidth: 1200, alignSelf: 'center', paddingHorizontal: espaco.tela, paddingTop: 20, paddingBottom: 40, gap: espaco.vao },
  // Dentro da folha do computador (casca.tsx), a tela usa a largura toda; o formulário fica numa coluna de 600 no meio.
  telaLarga: { maxWidth: undefined, paddingHorizontal: 40, paddingTop: espaco.telaLarga, paddingBottom: 40, gap: espaco.vaoLargo },
  telaEstreita: { maxWidth: 680, alignSelf: 'center' },
  pilha: { gap: espaco.vao },
  duas: { flexDirection: 'row', alignItems: 'flex-start', gap: espaco.vaoLargo },
  colunaLarga: { flex: 1.6, minWidth: 0 },
  colunaEstreita: { flex: 1, minWidth: 300 },
  colunaAlta: { alignSelf: 'stretch' },
  titulo: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: tamanho.tituloTela, lineHeight: 34, color: cor.tinta },
  tituloLargo: { fontSize: 40, lineHeight: 44 },
  tituloComprido: { fontSize: 20, lineHeight: 26 }, // TRANSPORTADORA ao lado do Ouvir
  tituloPlaca: { flexShrink: 1, fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 24, lineHeight: 30, color: cor.tinta },
  tituloViva: { fontSize: tamanho.tituloTela, lineHeight: 36 },
  texto: base,
  tinta2: { color: cor.tinta2 },
  apoio: { ...base, fontSize: tamanho.apoio, lineHeight: 22, color: cor.tinta2 },
  forte: { ...base, fontWeight: '700' },
  numero: { flexShrink: 0, fontVariant: ['tabular-nums'] },
  encolhe: { flex: 1, minWidth: 0 },
  // Dentro de `entre`: o texto que divide a linha com um selo ou um valor. Sem 180 px livres, o outro desce, e a palavra não quebra no meio.
  divideLinha: { flexGrow: 1, flexShrink: 1, flexBasis: 180, minWidth: 0 },
  chamada: { gap: 10 },
  comOuvir: { flexDirection: 'row', alignItems: 'flex-start', gap: 16 },
  aoLadoDoOuvir: { minHeight: ALTURA_DO_OUVIR, justifyContent: 'center' },
  sobreMarca: { color: cor.sobreMarca },
  voltar: { alignSelf: 'flex-start', minHeight: alvo.minimo, flexDirection: 'row', alignItems: 'center', gap: 8 },
  textoVoltar: { ...base, fontWeight: '700', color: cor.acao, textDecorationLine: 'underline' },
  placa: { backgroundColor: cor.bloco, borderRadius: raio.placa, borderWidth: 1, borderColor: cor.bordaPlaca, padding: espaco.placa - 1, gap: 14 },
  placaViva: { backgroundColor: cor.marca, borderColor: cor.marca },
  entre: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  selo: { flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-start', maxWidth: '100%', gap: 6, minHeight: 30, paddingVertical: 4, paddingLeft: 8, paddingRight: 12, borderRadius: raio.redondo, flexShrink: 0 },
  textoSelo: { flexShrink: 1, fontFamily: letra.texto, fontSize: 15, lineHeight: 20, fontWeight: '700' },
  item: { paddingVertical: 14 },
  justo: { paddingVertical: 6 },
  primeiro: { paddingTop: 0 },
  ultimo: { paddingBottom: 0 },
  fio: { borderTopWidth: 1, borderTopColor: cor.linha },
  linhaTabela: { flexDirection: 'row', alignItems: 'center', gap: 16 },
  cabecaTabela: { fontSize: 14, fontWeight: '600' },
  linhaDaTabela: { minHeight: 56, paddingVertical: 6, borderTopWidth: 1, borderTopColor: cor.linha },
  cartoes: { gap: 12 },
  cartao: { flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: cor.bloco, borderRadius: raio.placa, borderWidth: 1, borderColor: cor.bordaPlaca, paddingVertical: 17, paddingLeft: espaco.placa - 1, paddingRight: 13 },
  dentroDoCartao: { flex: 1, minWidth: 0, gap: 8 },
  trilhoDoCartao: { width: 12, alignItems: 'center', paddingTop: 7 },
  bolaDoCartao: { width: 12, height: 12, borderRadius: 6, borderWidth: 3, borderColor: cor.tinta },
  tracoDoCartao: { flex: 1, width: 2, backgroundColor: cor.tinta, opacity: 0.4, marginBottom: -7 },
  valorDoCartao: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 24, lineHeight: 30, color: cor.tinta, fontVariant: ['tabular-nums'] },
  peDoCartao: { flexDirection: 'row', justifyContent: 'space-between', gap: 12 },
  achado: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: alvo.minimo, paddingVertical: 10 },
  linhaLink: { flexDirection: 'row', alignItems: 'center', gap: 14, minHeight: 56 },
  linhaAtual: { backgroundColor: cor.acaoFundo, borderRadius: raio.campo, marginHorizontal: -8, paddingHorizontal: 8 },
  seloDaLinha: { marginTop: 4 },
  icone: { width: 48, height: 48, borderTopLeftRadius: 24, borderTopRightRadius: 24, borderBottomRightRadius: 24, borderBottomLeftRadius: 16, alignItems: 'center', justifyContent: 'center' },
  rotuloDado: { flexShrink: 0, maxWidth: '55%' },
  valorDado: { flexGrow: 1, flexShrink: 1, flexBasis: 150, minWidth: 0, textAlign: 'right' },
  valorCurto: { flexBasis: 'auto' }, // "4" fica na linha do rótulo
  dado: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', gap: 16, paddingVertical: 6 },
  alvoDaChave: { minHeight: alvo.minimo, justifyContent: 'center' },
  chave: { width: 60, height: 34, padding: 3, borderRadius: raio.redondo, borderWidth: 2, borderColor: cor.tinta2, backgroundColor: cor.placa2, justifyContent: 'center', alignItems: 'flex-start' },
  bolinha: { width: 24, height: 24, borderRadius: raio.redondo, backgroundColor: cor.tinta2 },
  marcar: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, minHeight: alvo.minimo, paddingVertical: 11 },
  caixa: { width: 28, height: 28, marginVertical: -1, borderRadius: 8, borderWidth: 2, borderColor: cor.controle, alignItems: 'center', justifyContent: 'center' },
  caixaMarcada: { backgroundColor: cor.acao, borderColor: cor.acao },
  linkTexto: { ...base, alignSelf: 'flex-start', minHeight: alvo.minimo, paddingVertical: 11, fontWeight: '700', color: cor.acao, textDecorationLine: 'underline' },
  aviso: { ...move.chega, flexDirection: 'row', alignItems: 'flex-start', gap: 12, borderRadius: raio.campo, paddingVertical: 14, paddingHorizontal: 16 },
  textoAviso: { ...base, flex: 1, minWidth: 0 },
  // Segurar: 96 px de altura e o raio da placa (DESIGN.md, components.segurar); o fundo enche da esquerda em 1 s.
  segurar: { minHeight: 96, borderRadius: raio.placa, backgroundColor: cor.acao, overflow: 'hidden', alignItems: 'center', justifyContent: 'center', gap: 4, paddingHorizontal: 24, paddingVertical: 12 },
  segurarSecundario: { backgroundColor: 'transparent', borderWidth: 2, borderColor: cor.controle },
  segurarProgresso: { position: 'absolute', left: 0, right: 0, top: 0, bottom: 0, transformOrigin: 'left', backgroundColor: cor.acaoForte },
  textoSegurar: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 27, lineHeight: 30, textAlign: 'center' },
  ajudaSegurar: { ...base, fontSize: tamanho.apoio, lineHeight: 20, textAlign: 'center' },
  sobreAcao: { color: cor.sobreAcao },
  tinta: { color: cor.tinta },
  valor: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 34, lineHeight: 40, color: cor.tinta },
  situacao: { flexDirection: 'row', alignItems: 'flex-start', gap: 10 },
  rodape: { gap: 8, padding: 12, paddingHorizontal: espaco.tela, backgroundColor: cor.placa, borderTopWidth: 1, borderTopColor: cor.linha },
  // Trajeto: anel vazio, traço a 40% e ponto cheio, na coluna de 22.
  ponto: { flexDirection: 'row', gap: 12 },
  trilho: { width: 22, alignItems: 'center', paddingTop: 4 },
  bola: { width: 18, height: 18, borderRadius: 9, borderWidth: 5 },
  traco: { flex: 1, width: 4, opacity: 0.4, marginBottom: -4 },
  // Linha do tempo: coluna de 32 com o ponto de 24.
  passo: { flexDirection: 'row', gap: 12 },
  colunaPasso: { width: 34, alignItems: 'center' },
  marcaPasso: { width: 24, height: 24, marginVertical: 5, borderRadius: 12, borderWidth: 3, borderColor: cor.controle, backgroundColor: cor.placa, alignItems: 'center', justifyContent: 'center' },
  passoFeito: { backgroundColor: cor.ok, borderColor: cor.ok },
  passoDesfez: { backgroundColor: cor.tinta2, borderColor: cor.tinta2 },
  passoAgora: { width: 34, height: 34, marginVertical: 0, borderRadius: 17, borderWidth: 5, borderColor: cor.acaoFundo, backgroundColor: cor.acao },
  fioPasso: { flex: 1, width: 3, backgroundColor: cor.linha, marginVertical: -2 },
  passoNumerado: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  numeroPasso: { width: 44, height: 44, borderRadius: 22, backgroundColor: cor.acaoFundo, alignItems: 'center', justifyContent: 'center' },
  lembrete: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
});
