// O cadastro que o app já preencheu: cada valor é uma linha, e o toque abre a edição ali mesmo. Aberto, só o que faltou.
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react';
import { Linking, Text, View } from 'react-native';

import { chamar, naFila } from './api';
import { escolherFoto } from './arquivo';
import { EscolhaQueRecolhe } from './cadastro';
import { Escolhido } from './cidade';
import { Botao, Campo, estilos } from './componentes';
import { mostrar } from './formatos';
import { lerCaminhao, type Caminhao } from './crlv';
import { porque } from './mensagem';
import { Aviso, botoes, LinhaLink, Placa, Texto } from './pecas';

/** `texto`: o valor como se lê, quando não é o que se digita. O campo vazio já vem aberto, e não se fecha enquanto a pessoa digita. */
export function CampoPreenchido({ mudar, texto, ...props }: Parameters<typeof Campo>[0] & { texto?: string }) {
  const [aberto, setAberto] = useState(false);
  if (!aberto && props.valor) {
    return <Escolhido rotulo={props.rotulo} texto={texto ?? (props.formato ? mostrar(props.formato, props.valor) : props.valor)} trocar={() => setAberto(true)} />;
  }
  return <Campo {...props} autoFocus={aberto} mudar={(v) => (setAberto(true), mudar(v))} />;
}

const SEM_RESPOSTA = { situacao: 'Ainda não conferido', texto: 'A ANTT não respondeu agora. O app confere de novo antes de emitir.' };
const TOM = { Confirmado: 'ok', Problema: 'aviso' } as const;
const TITULO: Record<string, string> = { Confirmado: 'Confirmado na ANTT', Problema: 'Confira o RNTRC' };

/** O RNTRC, conferido na ANTT ao sair do campo (rota/emissor/antt.py). Só avisa. `conferir`: já há certificado para perguntar. */
export function CampoRntrc({ valor, mudar, conferir }: { valor: string; mudar: (v: string) => void; conferir: boolean }) {
  const [achado, setAchado] = useState<{ de: string; situacao: string; texto: string }>();
  const [saiu, setSaiu] = useState(false);
  const digitando = useRef(false);
  const certo = [8, 9].includes(valor.replace(/\D/g, '').length);
  const perguntar = async () => {
    if (!conferir || !certo || achado?.de === valor) return;
    setAchado({ de: valor, situacao: '', texto: 'Conferindo na ANTT.' });
    const resposta = await naFila('rota.emissor.antt.conferir_rntrc', { rntrc: valor }).catch(() => undefined);
    setAchado((atual) => (atual?.de === valor ? { de: valor, ...(resposta ?? SEM_RESPOSTA) } : atual));
  };
  useEffect(() => {
    if (!digitando.current) void perguntar(); // o que já veio preenchido
  }, [valor, conferir]);
  // O toque que tirou o foco termina antes de a resposta empurrar a tela: sem a espera, ele caía no vazio e a chave PIX não entrava.
  const saiuDoCampo = () => setTimeout(() => ((digitando.current = false), setSaiu(true), void perguntar()), 300);
  return (
    <View>
      <CampoPreenchido rotulo="RNTRC" valor={valor} keyboardType="number-pad" erro={saiu && valor && !certo ? 'O RNTRC tem 8 números.' : undefined}
        mudar={(v) => ((digitando.current = true), setSaiu(false), mudar(v))} onBlur={saiuDoCampo} />
      {achado?.de === valor ? <Aviso tom={TOM[achado.situacao as keyof typeof TOM] ?? 'info'} titulo={TITULO[achado.situacao] ?? achado.situacao} texto={achado.texto} /> : null}
    </View>
  );
}

/** A inscrição que o app procura sozinho na SEFAZ. Não achou: o campo, onde ela está escrita e "Não sei", que abre o chamado. */
export function CampoInscricao({ valor, mudar, opcoes = [], buscando }: { valor: string; mudar: (v: string) => void; opcoes?: string[]; buscando: boolean }) {
  const [recado, setRecado] = useState<{ tom: 'ok' | 'erro'; texto: string }>();
  const pedido = useRef(globalThis.crypto?.randomUUID?.());
  if (opcoes.length > 1) return <EscolhaQueRecolhe aberta={!valor} rotulo="Inscrição estadual" opcoes={Object.fromEntries(opcoes.map((i) => [i, i]))} valor={valor} mudar={mudar} />;
  if (!valor && buscando) return <Aviso tom="info" texto="Procurando a sua inscrição estadual na SEFAZ." />;
  const naoSei = () =>
    chamar('rota.nucleo.chamado.abrir', { texto: 'Não sei a minha inscrição estadual. Podem achar para mim?', pedido: pedido.current }).then(
      () => setRecado({ tom: 'ok', texto: 'Pedido enviado. A equipe procura e responde no seu e-mail. Pode seguir com o resto: a SEFAZ só pede a inscrição na hora de emitir.' }),
      (e) => setRecado({ tom: 'erro', texto: porque(e) }),
    );
  return (
    <>
      <CampoPreenchido rotulo="Inscrição estadual" valor={valor} mudar={mudar} ajuda={valor ? undefined : 'Está em qualquer nota que a sua empresa já emitiu. O seu contador também sabe.'} />
      {valor ? null : recado ? <Aviso {...recado} /> : <LinhaLink icone="circle-help" titulo="Não sei a minha inscrição" sub="A equipe procura para você" acao={naoSei} />}
    </>
  );
}

/** A foto ou o PDF do documento do caminhão, que preenche a placa e os tipos. `aoLer` recebe o que deu para ler. */
export function FotoDoCaminhao({ aoLer, aMao }: { aoLer: (lido: Caminhao, aviso?: string) => void; aMao: () => void }) {
  const [lendo, setLendo] = useState(false);
  const [erro, setErro] = useState('');
  const ler = async (camera: boolean) => {
    setErro('');
    const arquivo = await escolherFoto(false, camera, camera ? 'image/*' : 'image/*,application/pdf');
    if (!arquivo) return;
    setLendo(true);
    try {
      const { veiculo, aviso } = await lerCaminhao(arquivo);
      aoLer(veiculo, aviso);
    } catch (e) {
      setErro(porque(e));
    }
    setLendo(false);
  };
  if (lendo) return <Aviso tom="info" texto="Lendo o documento do caminhão." />;
  return (
    <>
      <Text style={estilos.ajuda}>Fotografe o documento do caminhão (CRLV). O app lê a placa e o tipo, e apaga a foto em seguida.</Text>
      <Aviso texto={erro} />
      <Botao icone="camera" texto="Fotografar o documento" acao={() => ler(true)} />
      <Botao secundario texto="Escolher a foto ou o PDF" acao={() => ler(false)} />
      <LinhaLink icone="pencil" titulo="Preencher à mão" acao={aMao} />
    </>
  );
}

const PEDIDO_AO_CONTADOR =
  'Olá! Uso o Nota Fácil Caminhoneiro para emitir CT-e e preciso de três números da minha empresa: a alíquota efetiva do Simples deste mês e, dentro dela, a parte do IBS e a da CBS. A partir de 01/03/2027 o CT-e pede o IBS e a CBS. Também preciso saber se a empresa optou pelo regime regular do IBS e da CBS.';
export const MandarAoContador = () => (
  <Botao secundario icone="share-2" texto="Mandar para o meu contador" acao={() => Linking.openURL(`https://wa.me/?text=${encodeURIComponent(PEDIDO_AO_CONTADOR)}`)} />
);

export type Item = {
  id: string;
  rotulo: string;
  /** Como o valor se lê. Vazio em campo opcional: "Não informado". */
  texto?: string;
  falta?: boolean;
  mudou?: boolean;
  /** O editor que já mostra o valor fechado (cidade, seguradora, listas) fica sempre à vista. */
  fechaSozinho?: boolean;
  campo: (aoTocar: boolean) => ReactNode;
  /** Fica junto do campo, aberto ou fechado: aviso da inscrição, do RNTRC. */
  nota?: ReactNode;
};

/** `erroEm`: o campo que o servidor recusou abre, para a recusa aparecer nele. */
export function Conferir({ titulo, itens, erro, erroEm, agindo, salvar, texto = 'Salvar' }: {
  titulo?: string; itens: Item[]; erro?: string; erroEm?: string; agindo?: boolean; salvar: () => unknown; texto?: string;
}) {
  const [abertos, setAbertos] = useState<string[]>([]);
  const falta = itens.filter((i) => i.falta);
  const resto = itens.filter((i) => !i.falta);
  const linha = (i: Item) => {
    const aberto = abertos.includes(i.id) || erroEm === i.id;
    return [
      i.falta || i.fechaSozinho || aberto ? <Fragment key={i.id}>{i.campo(aberto && !i.falta)}</Fragment>
        : <Escolhido key={i.id} rotulo={i.rotulo} texto={i.texto || 'Não informado'} trocar={() => setAbertos((antes) => [...antes, i.id])} />,
      i.nota ? <Fragment key={`${i.id}-nota`}>{i.nota}</Fragment> : null,
    ];
  };
  const fim = (
    <>
      {erroEm ? null : <Aviso texto={erro ?? ''} />}
      <Botao e={botoes} ocupado={agindo} texto={texto} acao={salvar} />
    </>
  );
  const mexido = resto.filter((i) => i.mudou).at(-1); // o botão fica logo abaixo do que a pessoa mexeu
  return (
    <>
      {falta.length ? (
        <Placa titulo={falta.length > 1 ? `Faltam ${falta.length} informações` : 'Falta 1 informação'}>
          <Texto apoio>O app não achou. O resto já está preenchido embaixo.</Texto>
          {falta.map(linha)}
          {mexido ? null : fim}
        </Placa>
      ) : null}
      {resto.length ? (
        <Placa titulo={titulo}>
          {resto.map((i) => [linha(i), i === mexido ? <Fragment key="fim">{fim}</Fragment> : null])}
        </Placa>
      ) : null}
    </>
  );
}
