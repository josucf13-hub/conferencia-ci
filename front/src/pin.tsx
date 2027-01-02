// Aparelho novo sem o arquivo à mão (#63): quem acabou de entrar só toca no botão; depois disso, o código do e-mail.
// O PIN de 6 números é uma proteção a mais, desligada por padrão, que a pessoa liga em Eu (rota/nucleo/aparelho.py).
import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { chamar } from './api';
import { assinatura, chavePublica } from './aparelho';
import { Botao, SeisNumeros, estilos as comuns } from './componentes';
import { Aviso, botoes, Chave, e as pecas, Texto } from './pecas';
import { cor, letra, tamanho } from './tema';
import { porque } from './mensagem';

// Formato de rota.nucleo.aparelho.meu_aparelho (rota/nucleo/test_aparelho.py).
export type MeuAparelho = { chave_publica: null | string; pin?: boolean; pede_codigo?: boolean; pin_travado?: boolean; nome?: string | null; registrado_em?: string | null };

const NAO_VALE = 'Sem repetição, sequência ou trecho do seu CPF.';
const PEDIR_PIN = 'Pedir PIN para emitir em outro celular';

/** No envio do certificado ou do arquivo de chaves, só para quem ligou a proteção: em branco, o PIN não muda. */
export function CampoPin(props: { valor: string; mudar: (v: string) => void; meu?: MeuAparelho }) {
  if (!props.meu?.pin) return null;
  return <SeisNumeros rotulo="PIN novo (em branco, fica o atual)" ajuda={NAO_VALE} valor={props.valor} mudar={props.mudar} secreto />;
}

// Abaixo do "Este aparelho só lê": com um toque, com o código do e-mail ou com o código e o PIN, este passa a emitir.
export function AparelhoNovo(props: { meu?: MeuAparelho; aoMudar: (meu: MeuAparelho) => void }) {
  const [destino, setDestino] = useState('');
  const [codigo, setCodigo] = useState('');
  const [pin, setPin] = useState('');
  const [erro, setErro] = useState('');

  if (!props.meu) return null;
  const { pin: comPin, pede_codigo: pedeCodigo } = props.meu;
  if (props.meu.pin_travado)
    return <Text style={comuns.erro}>O PIN foi errado 5 vezes. Para emitir daqui, envie de novo o certificado ou o arquivo de chaves; lá você cria um PIN novo.</Text>;

  async function agir(acao: () => Promise<void>) {
    setErro('');
    try {
      await acao();
    } catch (e) {
      setErro(porque(e));
      props.aoMudar(await chamar('rota.nucleo.aparelho.meu_aparelho')); // um erro pode ter travado o PIN, e a entrada recente pode ter vencido
    }
  }
  const pedir = () => agir(async () => setDestino((await chamar('rota.nucleo.aparelho.pedir_codigo', { chave_aparelho: await chavePublica(true) })).destino));
  const registrar = () =>
    agir(async () => {
      const meu = await chamar('rota.nucleo.aparelho.emitir_por_este', { codigo: codigo || undefined, pin_secret: pin || undefined, chave_aparelho: await chavePublica(true) });
      setPin('');
      props.aoMudar(meu);
    });

  return (
    <View style={estilos.bloco}>
      <Text style={estilos.texto}>{[pedeCodigo && `Use um código que mandamos ao seu e-mail${comPin ? ' e o seu PIN' : ''}.`, props.meu.chave_publica && 'Ao tocar em Emitir por este aparelho, o aparelho ou app anterior para de emitir e sai do app.'].filter(Boolean).join(' ')}</Text>
      {!pedeCodigo ? (
        <Botao texto="Emitir por este aparelho" acao={registrar} />
      ) : !destino ? (
        <Botao texto="Mandar código ao e-mail" acao={pedir} />
      ) : (
        <>
          <Text style={estilos.texto}>{`Mandamos o código para ${destino}.`}</Text>
          <SeisNumeros rotulo="Código do e-mail" valor={codigo} mudar={setCodigo} codigo />
          {comPin ? <SeisNumeros rotulo="Seu PIN" ajuda="Os 6 números que você criou para proteger a emissão." valor={pin} mudar={setPin} secreto /> : null}
          <Botao texto="Emitir por este aparelho" acao={registrar} />
          <Botao texto="Mandar outro código" acao={pedir} secundario />
        </>
      )}
      {!!erro && (
        <Text role="alert" style={comuns.erro}>
          {erro}
        </Text>
      )}
    </View>
  );
}

/** Em Eu: liga e desliga a proteção, só pelo aparelho que emite. */
export function ProtecaoPin() {
  const [meu, setMeu] = useState<MeuAparelho>();
  const [este, setEste] = useState(false);
  const [aberto, setAberto] = useState(false);
  const [pin, setPin] = useState('');
  const [erro, setErro] = useState('');
  const ler = async () => {
    const lido: MeuAparelho = await chamar('rota.nucleo.aparelho.meu_aparelho');
    setEste(!!lido.chave_publica && lido.chave_publica === (await chavePublica()));
    setMeu(lido);
  };
  useEffect(() => {
    ler().catch(() => undefined); // sem sinal, a linha não aparece
  }, []);
  if (!meu?.chave_publica) return null; // nenhum aparelho emite ainda: não há o que proteger
  const ligado = Boolean(meu.pin);
  const mudar = async () => {
    setErro('');
    try {
      setMeu(await chamar('rota.nucleo.aparelho.pedir_pin', { ligado: ligado ? 0 : 1, pin_secret: pin }, await assinatura('Pedir PIN', 'conta')));
      setAberto(false);
    } catch (e) {
      setErro(porque(e));
      await ler().catch(() => undefined); // um erro pode ter travado o PIN
    }
    setPin('');
  };
  return (
    <>
      <View style={estilos.linha}>
        <View style={estilos.encolhe}>
          <Text style={pecas.forte}>{PEDIR_PIN}</Text>
          <Texto apoio>{este ? 'Além do código do e-mail' : 'Mude pelo aparelho que emite'}</Texto>
        </View>
        {este ? <Chave rotulo={PEDIR_PIN} ligada={ligado} mudar={() => setAberto(!aberto)} /> : <Texto apoio>{ligado ? 'Ligado' : 'Desligado'}</Texto>}
      </View>
      {aberto && meu.pin_travado ? (
        <Aviso tom="aviso" texto="O PIN travou depois de 5 erros. Envie de novo o certificado ou o arquivo de chaves para destravar." />
      ) : aberto ? (
        <View style={estilos.bloco}>
          <SeisNumeros rotulo={ligado ? 'Seu PIN' : 'Crie um PIN de 6 números'} ajuda={ligado ? undefined : NAO_VALE} valor={pin} mudar={setPin} secreto />
          <Botao e={botoes} texto={ligado ? 'Desligar o PIN' : 'Ligar o PIN'} acao={mudar} />
        </View>
      ) : null}
      <Aviso texto={erro} />
    </>
  );
}

// Mesmas medidas da tela Documentos: o texto é o do corpo da placa.
const estilos = StyleSheet.create({
  bloco: { width: '100%' },
  linha: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  encolhe: { flex: 1 },
  texto: { fontFamily: letra.texto, fontSize: tamanho.texto, lineHeight: 26, color: cor.tinta, marginBottom: 12 },
});
