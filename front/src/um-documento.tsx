// Documentos, um de cada vez: o certificado, a liberação no estado e o aparelho que emite, cada um na sua tela, como no
// protótipo aprovado. São as mesmas chamadas da tela Documentos, que segue inteira para quem está se cadastrando.
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState, type ReactNode } from 'react';
import { Linking, View } from 'react-native';

import { OssoTitulo } from './carregando';
import { Botao } from './componentes';
import { LiberacaoDoCNPJ, type Liberacao } from './liberacao';
import { Aviso, BotaoLink, botoes, Coluna, Dados, data, dataHora, documento, Duas, Lembretes, LinhaLink, PassoNumerado, Placa, Selo, Tela, Texto, Titulo, Voltar, useLargo } from './pecas';
import { faltaNoCadastro, useParaEmitir } from './para-emitir';
import { AparelhoNovo, type MeuAparelho } from './pin';
import { estado, noEstado } from './ufs';

export type Ver = 'certificado' | 'estado' | 'aparelho';
type Props = {
  ver: Ver;
  emitente: { cnpj: string | null; razao_social: string; uf?: string | null } | null;
  certificado: { situacao: string; validade: string; dias_para_vencer: number; renovar: boolean; arquivo?: string | null; enviado_em?: string } | null;
  certificadora: { url: string; instrucao: string } | null;
  aparelho?: MeuAparelho;
  esteAparelho: boolean;
  verAparelho: (meu: MeuAparelho) => void;
  /** O arquivo, a senha e Enviar certificado: a mesma peça de Documentos. */
  envio: ReactNode;
  /** Remover certificado, com a confirmação quando há MDF-e aberto. */
  remover: ReactNode;
  erro: string;
  aviso: string;
};

function Moldura({ titulo, sub, erro, aviso, voltar, children }: { titulo?: string; sub?: string; erro: string; aviso: string; voltar?: ReactNode; children: ReactNode }) {
  return (
    <Tela>
      {voltar ?? <Voltar href="/eu" texto="Eu" />}
      {titulo ? <Titulo>{titulo}</Titulo> : <OssoTitulo linhas={2} />}
      {sub ? <Texto>{sub}</Texto> : null}
      <Aviso texto={erro} />
      <Aviso texto={aviso} tom="ok" />
      <Duas>{children}</Duas>
    </Tela>
  );
}

export function UmDocumento(props: Props) {
  if (props.ver === 'estado') return <Estado {...props} />;
  if (props.ver === 'aparelho') return <Aparelho {...props} />;
  return <Certificado {...props} />;
}

const quem = (a?: MeuAparelho): [string, string][] => [
  ...(a?.nome ? [['Aparelho', a.nome] as [string, string]] : []),
  ...(a?.registrado_em ? [['Desde', dataHora(a.registrado_em)] as [string, string]] : []),
];

function Certificado({ aparelho, emitente, certificado: c, certificadora, esteAparelho, envio, remover, erro, aviso }: Props) {
  const largo = useLargo();
  // Celular novo: chegou aqui para enviar de novo. No computador, o menu abre a situação do certificado.
  const [enviando, setEnviando] = useState(!largo && !esteAparelho);
  const [naoTenho, setNaoTenho] = useState(Boolean(useLocalSearchParams<{ semArquivo?: string }>().semArquivo)); // vindo do Início
  useEffect(() => {
    if (aviso) setEnviando(false); // enviado: volta para a situação do certificado
  }, [aviso]);
  const falta = faltaNoCadastro(useParaEmitir().posso);
  const vencido = Boolean(c && (c.situacao !== 'Ativo' || c.dias_para_vencer < 0));
  const site = certificadora ? () => Linking.openURL(certificadora.url) : undefined;

  if (naoTenho) {
    return (
      <Moldura titulo="Como conseguir o certificado" sub="Ele é comprado numa certificadora, à parte do plano. O preço é dela." erro={erro} aviso={aviso}>
        <Coluna>
          <Placa>
            <PassoNumerado numero={1} titulo="Pergunte ao seu contador" sub="Se o seu CNPJ já tem um A1, ele pode estar com o arquivo." />
            <PassoNumerado numero={2} titulo="Se não tiver, peça um e-CNPJ do tipo A1" sub="A1 é arquivo. O A3 vem em cartão ou chaveiro e não serve aqui." />
            <PassoNumerado numero={3} titulo="Guarde o arquivo e a senha" sub="O nome do arquivo termina em .pfx ou .p12." />
            <PassoNumerado numero={4} titulo="Volte e envie deste aparelho" />
            <Botao e={botoes} icone="upload" texto="Já tenho o arquivo" acao={() => setNaoTenho(false)} />
            {site ? <Botao e={botoes} secundario texto="Abrir o site da certificadora" acao={site} /> : null}
            {certificadora ? <Texto apoio>{certificadora.instrucao}</Texto> : null}
          </Placa>
          <LinhaLink icone="id-card" titulo="Não tenho CNPJ" sub="Veja o que dá para emitir só com o seu CPF" href="/documentos?cpf=1" />
        </Coluna>
        <Coluna estreita>
          <Placa titulo="O que pedir">
            <Dados linhas={[['Tipo', 'e-CNPJ A1'], ['No nome de', 'Seu CNPJ'], ['Formato', 'Arquivo .pfx ou .p12']]} />
            <Texto apoio>Comprou de uma certificadora parceira? O certificado chega sozinho e só vale depois que você confirmar aqui no app.</Texto>
          </Placa>
        </Coluna>
      </Moldura>
    );
  }
  if (c && !enviando && !vencido) {
    return (
      <Moldura titulo="Certificado recebido" sub={esteAparelho ? 'Este aparelho já assina as suas Notas.' : 'Ele está guardado. Este aparelho só mostra as Notas.'} erro={erro} aviso={aviso}>
        <Coluna>
          <Placa>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
              <Selo texto={c.renovar ? 'Perto de vencer' : 'Em dia'} tom={c.renovar ? 'aviso' : 'ok'} />
              <Selo texto={`Vale até ${data(c.validade)}`} tom="neutro" icone="calendar" />
            </View>
            <Dados
              linhas={[
                ...(emitente ? ([['Titular', emitente.razao_social], ['CNPJ', documento(emitente.cnpj ?? '')]] as [string, string][]) : []),
                ...((c.arquivo ? [['Arquivo', c.arquivo]] : []) as [string, string][]),
                ...((c.enviado_em ? [['Enviado em', dataHora(c.enviado_em)]] : []) as [string, string][]),
                ['Emite por', esteAparelho ? 'Este aparelho' : (aparelho?.nome ?? 'Outro aparelho')],
              ]}
            />
            {c.renovar ? (
              <>
                <Aviso tom="aviso" texto={`Vence em ${c.dias_para_vencer} dias: renove para não parar de emitir.`} />
                <Botao e={botoes} icone="upload" texto="Enviar o certificado novo" acao={() => setEnviando(true)} />
              </>
            ) : falta ? (
              <BotaoLink href={{ pathname: '/documentos', params: falta }} texto="Continuar o cadastro" />
            ) : esteAparelho ? (
              <BotaoLink href="/documentos?ver=estado" texto="Ver a liberação no estado" />
            ) : (
              <BotaoLink href="/documentos?ver=aparelho" texto="Emitir por este aparelho" />
            )}
          </Placa>
        </Coluna>
        <Coluna estreita>
          <Placa titulo="Cuidar do certificado">
            <Texto>Avisamos 30, 15 e 7 dias antes de vencer.</Texto>
            <LinhaLink icone="upload" titulo="Enviar um certificado novo" acao={() => setEnviando(true)} />
            {remover}
          </Placa>
        </Coluna>
      </Moldura>
    );
  }
  if (c && !enviando) {
    return (
      <Moldura
        titulo={c.dias_para_vencer < 0 || c.situacao === 'Vencido' ? 'Esse certificado venceu' : `Certificado ${c.situacao.toLowerCase()}`}
        sub={`Ele ${c.dias_para_vencer < 0 ? 'valeu' : 'vale'} até ${data(c.validade)}. Peça outro na certificadora e envie o arquivo novo.`}
        erro={erro}
        aviso={aviso}
      >
        <Coluna>
          <Placa>
            {emitente ? <Dados linhas={[['Titular', emitente.razao_social], ['CNPJ', documento(emitente.cnpj ?? '')]]} /> : null}
            {site ? <Botao e={botoes} texto="Renovar na certificadora" acao={site} /> : null}
            <Botao e={botoes} secundario={Boolean(site)} icone="upload" texto="Já tenho o arquivo novo" acao={() => setEnviando(true)} />
          </Placa>
        </Coluna>
        <Coluna estreita>
          <Placa titulo="Enquanto isso">
            <Lembretes itens={['As Notas prontas continuam abrindo', 'PDF e XML continuam para baixar']} />
            <Lembretes nao itens={['Emitir, cancelar e encerrar esperam o certificado novo']} />
          </Placa>
        </Coluna>
      </Moldura>
    );
  }
  const antes = (
    <Placa titulo="Antes de enviar">
      <Lembretes itens={['Envie do aparelho que vai na boleia. Só ele vai emitir.', 'Você pode remover o certificado quando quiser.']} />
    </Placa>
  );
  return (
    <Moldura titulo="Envie o certificado A1" sub="É o arquivo que assina a Nota pelo seu CNPJ." erro={erro} aviso={aviso}>
      <Coluna>
        {largo ? null : antes}
        <Placa>{envio}</Placa>
      </Coluna>
      <Coluna estreita>
        {largo ? antes : null}
        <Botao e={botoes} secundario texto="Ainda não tenho certificado" acao={() => setNaoTenho(true)} />
      </Coluna>
    </Moldura>
  );
}

function Estado({ emitente, certificado, erro, aviso }: Props) {
  const [dados, setDados] = useState<Liberacao>();
  const [testando, setTestando] = useState(false);
  const uf = dados?.uf || emitente?.uf;
  const em = uf ? ` ${noEstado(uf)}` : '';
  const liberado = Boolean(dados?.liberado);
  const [lido, setLido] = useState(!(emitente && certificado?.situacao === 'Ativo')); // sem o A1, não há resposta a esperar
  const [titulo, sub] = !lido ? [] : testando
    ? [`Perguntando à SEFAZ${em}`, 'O app confere se o seu CNPJ já pode emitir CT-e. Leva poucos segundos.']
    : liberado
      ? [`Seu CNPJ já pode emitir${em}`]
      : dados?.situacao === 'Não liberado'
        ? [`${uf ? estado(uf) : 'O estado'} ainda não liberou o seu CNPJ`, 'Quem libera é a SEFAZ do estado.']
        : [`Peça a liberação${em}`, 'Cada estado libera o CNPJ antes do primeiro CT-e. O pedido é feito por você.'];
  return (
    <Moldura titulo={titulo} sub={sub} erro={erro} aviso={aviso}>
      <Coluna>
        <Placa>
          {emitente && certificado?.situacao === 'Ativo' ? (
            <LiberacaoDoCNPJ
              uf={emitente.uf}
              cnpj={documento(emitente.cnpj ?? '')}
              semTitulo
              aoMudar={(d, t, l) => (setDados(d), setTestando(t), setLido(l))}
              liberado={<BotaoLink href="/nota" icone="camera" texto="Criar nota" />}
            />
          ) : (
            <>
              <Texto>O teste usa o seu certificado. Envie o certificado A1 primeiro.</Texto>
              <BotaoLink href="/documentos?ver=certificado" icone="upload" texto="Enviar o certificado" />
            </>
          )}
        </Placa>
      </Coluna>
      <Coluna estreita>
        {liberado && !testando ? (
          <Placa titulo="Tem filial em outro estado?">
            <Texto>A liberação vale por estado. Se for emitir por lá também, peça na SEFAZ de lá.</Texto>
          </Placa>
        ) : (
          <Placa titulo="Antes da liberação">
            <Lembretes itens={['Emitir a NFS-e do frete dentro da cidade', 'Preencher Nota e guardar como rascunho']} />
            <Lembretes nao itens={['Emitir CT-e e MDF-e de uma cidade para outra']} />
          </Placa>
        )}
      </Coluna>
    </Moldura>
  );
}

function Aparelho({ emitente, aparelho, esteAparelho, verAparelho, erro, aviso }: Props) {
  // O autônomo não tem certificado: o aparelho dele se registra ao enviar as chaves do vínculo.
  const soCpf = Boolean(emitente && !emitente.cnpj);
  const enviar = (principal: boolean) => (
    <BotaoLink href={soCpf ? '/documentos' : '/documentos?ver=certificado'} secundario={!principal} icone="upload" texto={soCpf ? 'Ver os documentos' : 'Enviar o certificado'} />
  );
  const regra = (
    <Placa titulo="Por que um aparelho só">
      <Texto>Quando outro aparelho passa a emitir, este sai do app, e avisamos no seu e-mail. Para ver as Notas aqui, basta entrar de novo.</Texto>
      <Texto>{aparelho?.pin ? 'O outro aparelho precisa do seu PIN.' : 'Quer mais proteção? Em Eu, ligue o PIN: sem ele, outro aparelho não emite no seu nome.'}</Texto>
    </Placa>
  );
  if (aparelho && !aparelho.chave_publica) {
    return (
      <Moldura titulo="Nenhum aparelho emite ainda" sub={`O aparelho por onde você envia ${soCpf ? 'os documentos' : 'o certificado'} passa a emitir.`} erro={erro} aviso={aviso}>
        <Coluna><Placa>{enviar(true)}</Placa></Coluna>
        <Coluna estreita>{regra}</Coluna>
      </Moldura>
    );
  }
  if (esteAparelho) {
    return (
      <Moldura titulo="Este aparelho emite as suas Notas" sub="Os outros aparelhos onde você entrar só mostram as Notas." erro={erro} aviso={aviso}>
        <Coluna>
          <Placa>
            <View style={{ alignSelf: 'flex-start' }}><Selo texto="Emite" tom="ok" icone="smartphone" /></View>
            <Dados linhas={quem(aparelho)} />
            <Lembretes itens={['Emite, cancela, corrige e encerra']} />
          </Placa>
        </Coluna>
        <Coluna estreita>
          {regra}
          <Placa titulo="Trocou de aparelho?">
            <Texto>{`Entre no aparelho novo com o seu CPF, abra esta tela e toque em Emitir por este aparelho.${aparelho?.pin ? ' Ele pede o código do e-mail e o seu PIN.' : ''}`}</Texto>
          </Placa>
        </Coluna>
      </Moldura>
    );
  }
  if (aparelho?.pin_travado) {
    return (
      <Moldura titulo="O PIN travou depois de 5 erros" sub="Foi para proteger o seu CNPJ. As suas Notas continuam aqui, para ler e baixar." erro={erro} aviso={aviso}>
        <Coluna>
          <Placa titulo="Para emitir deste aparelho">
            <View style={{ alignSelf: 'flex-start' }}><Selo texto="Travado" tom="erro" icone="lock" /></View>
            <Texto>Envie o certificado A1 de novo. Na mesma tela, você cria um PIN novo.</Texto>
            {enviar(true)}
            <BotaoLink secundario href="/notas" texto="Ver as Notas" />
          </Placa>
        </Coluna>
        <Coluna estreita>
          <Aviso tom="aviso" titulo="Não foi você?" texto="Alguém entrou na sua conta e tentou o PIN. Avise o suporte agora.">
            <BotaoLink secundario href="/chamados" icone="message-circle" texto="Falar com o suporte" />
          </Aviso>
          {regra}
        </Coluna>
      </Moldura>
    );
  }
  return (
    <Moldura titulo="Este aparelho só mostra as Notas" sub={aparelho?.pin ? 'Para emitir por aqui, use o código do e-mail e o seu PIN.' : aparelho?.pede_codigo ? 'Para emitir por aqui, use o código do e-mail.' : 'Para emitir por aqui, toque no botão.'} erro={erro} aviso={aviso}>
      <Coluna>
        <Placa titulo="Emitir deste aparelho"><AparelhoNovo meu={aparelho} aoMudar={verAparelho} /></Placa>
      </Coluna>
      <Coluna estreita>
        <Aviso tom="info" titulo="O outro aparelho sai do app" texto="Ele para de emitir. Para ver as Notas nele, basta entrar de novo." />
        {quem(aparelho).length ? <Placa titulo="Quem emite hoje"><Dados linhas={quem(aparelho)} /></Placa> : null}
        {aparelho?.pin ? (
          <Placa titulo="Não lembra o PIN?">
            <Texto>Envie o certificado de novo por este aparelho e crie outro PIN.</Texto>
            {enviar(false)}
          </Placa>
        ) : null}
        {regra}
      </Coluna>
    </Moldura>
  );
}
