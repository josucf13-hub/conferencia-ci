import { router, useLocalSearchParams, type Href } from 'expo-router';
import { useEffect, useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { alvo, anima, cor, letra, raio } from '../tema';

import { chamar as chamarApi } from '../api';
import { assumirAparelho } from '../rascunho-guardado';
import { Retomar } from '../retomar';
import { Botao, Campo, SeisNumeros } from '../componentes';
import { erroDoDocumento } from '../formatos';
import { botoes } from '../pecas';
import { marcarSessao } from '../sinal';
import { porque } from '../mensagem';
import { QuemSomos, Suporte } from '../suporte';
import { CaixaDosTermos, conferirTermos } from '../termos';

const EXCLUIDA = 'Conta excluída. Para usar o app de novo, entre com o CPF: a conta começa do zero.';
type Etapa = 'cpf' | 'email' | 'codigo' | 'retomar';

const chamar = (metodo: string, corpo: Record<string, string>) => chamarApi(`rota.nucleo.entrar.${metodo}`, corpo);

// Quem abriu o Desk neste navegador (rota/web.py): entrar no app troca a sessão, então a tela avisa antes.
const rota = (globalThis as { rota?: { csrf?: string | null; desk?: string | null } }).rota;
const desk = rota?.desk;
// Abriu o app já nesta tela com a sessão valendo. Vale uma vez: se ela vencer com o app aberto, esta tela pede o código.
let jaDentro = Boolean(rota?.csrf && !desk && globalThis.location?.pathname.endsWith('/entrar'));

export default function Entrar() {
  const [etapa, setEtapa] = useState<Etapa>('cpf');
  const [cpf, setCpf] = useState('');
  const [email, setEmail] = useState('');
  const [codigo, setCodigo] = useState('');
  const [erro, setErro] = useState('');
  const [erroCpf, setErroCpf] = useState('');
  const [erroEmail, setErroEmail] = useState('');
  const [erroTermos, setErroTermos] = useState('');
  const [enviando, setEnviando] = useState(false);
  const [criando, setCriando] = useState(false); // na etapa do código, de que botão a pessoa veio
  const [aceito, setAceito] = useState(false);
  // O link da Nota preparada (#88) aberto antes do login: depois de entrar, volta para ele.
  // volta: a tela em que a sessão acabou (sessao.tsx)
  const { preparada, excluida, volta } = useLocalSearchParams<{ preparada?: string; excluida?: string; volta?: string }>();
  const [aviso, setAviso] = useState(excluida ? EXCLUIDA : ''); // vindo de Eu, depois de excluir a conta

  /** O erro do CPF aparece junto do campo, antes de o servidor recusar. */
  const cpfErrado = (vazio: string) => {
    const errado = cpf ? erroDoDocumento('cpf', cpf) : vazio;
    setErroCpf(errado);
    return !!errado;
  };
  const criar = () => {
    if (cpfErrado('')) return;
    setErro('');
    setAviso('');
    setCodigo('');
    setEtapa('email');
  };

  async function agir(acao: () => Promise<void>) {
    setErro('');
    setEnviando(true);
    try {
      await acao();
    } catch (e) {
      setErro(porque(e));
    } finally {
      setEnviando(false);
    }
  }

  /** Tudo o que está errado na tela aparece de uma vez. */
  const recusado = () => {
    const semCpf = cpfErrado('Digite o seu CPF.');
    if (etapa !== 'email') return semCpf;
    const semEmail = !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
    setErroEmail(semEmail ? 'Confira o e-mail. Exemplo: nome@email.com' : '');
    setErroTermos(aceito ? '' : 'Marque que você leu e aceita os Termos de uso.');
    return semCpf || semEmail || !aceito;
  };
  const pedirCodigo = () =>
    recusado() ? undefined : agir(async () => {
      const nova = etapa === 'email' || (etapa === 'codigo' && criando);
      await chamar('pedir_codigo', nova ? { cpf, email } : { cpf });
      // O servidor não diz se o CPF tem conta; o texto vale para os dois casos.
      const cadastrado = 'Se este CPF já tem conta, o código foi para o e-mail ou WhatsApp cadastrado nela.';
      setAviso(`${etapa === 'codigo' ? 'Pedimos outro código. O de antes não vale mais. ' : ''}${nova ? `Primeiro acesso: o código foi para ${email.trim()}. ` : ''}${cadastrado} Ele vale por 10 minutos.`);
      setCriando(nova);
      setCodigo('');
      setEtapa('codigo');
    });

  const daqui = volta && /^\/(?![/\\])/.test(volta) ? (volta as Href) : undefined; // só endereço do próprio app
  const destino = (): Href => (preparada ? { pathname: '/preparada', params: { c: preparada } } : (daqui ?? '/inicio'));
  useEffect(() => {
    if (jaDentro) router.replace(destino());
    jaDentro = false;
  }, []);

  async function dentro() {
    // Antes de qualquer outra coisa: se os Termos falharem, o que era de outra pessoa já saiu do aparelho.
    const eraDeOutra = await assumirAparelho();
    await conferirTermos(aceito);
    // Outra pessoa usava este aparelho: página nova, para nenhuma tela dela continuar aberta por baixo.
    if (eraDeOutra)
      return globalThis.location.replace(preparada ? `/emissor/preparada?c=${encodeURIComponent(preparada)}` : '/emissor/inicio');
    marcarSessao(true);
    // A tela de antes ainda está montada, com o que foi preenchido. Se o app foi fechado no meio, ela abre de novo.
    if (daqui && router.canGoBack()) router.back();
    else router.replace(destino());
  }

  const entrar = (numeros = codigo) =>
    agir(async () => {
      await chamar('entrar', { cpf, codigo: numeros });
      await dentro();
    });
  // O sexto número já entra; o botão fica para tentar de novo.
  const digitar = (numeros: string) => {
    setCodigo(numeros);
    if (numeros.length === 6 && numeros !== codigo && !enviando) entrar(numeros);
  };

  return (
    <ScrollView style={estilos.fundo} contentContainerStyle={estilos.tela} keyboardShouldPersistTaps="handled">
      <View style={estilos.marcaLinha}>
        <Image source={require('../../assets/simbolo.png')} style={[estilos.simbolo, anima.carimbo]} aria-hidden accessible={false} />
        <Text style={estilos.marca}>{'Nota Fácil\nCaminhoneiro'}</Text>
      </View>
      <Text role="heading" aria-level={1} style={estilos.titulo}>
        {etapa === 'email' || (etapa === 'codigo' && criando) ? 'Criar conta' : 'Entrar'}
      </Text>
      {!!desk && (
        <Text style={estilos.ajuda}>
          Você está conectado no Desk como {desk}. Ao entrar no app, essa sessão do Desk é encerrada neste navegador.
        </Text>
      )}

      <View style={estilos.coluna}>
        <Campo rotulo="CPF" formato="cpf" valor={cpf} mudar={(v) => (setCpf(v), setErroCpf(''))} erro={erroCpf} autoComplete="off" editable={etapa === 'cpf' || etapa === 'email'} />
        {etapa === 'email' && (
          <>
            <Text style={estilos.ajuda}>Diga o e-mail que vai receber o código.</Text>
            <Campo rotulo="E-mail" valor={email} mudar={(v) => (setEmail(v), setErroEmail(''))} erro={erroEmail} keyboardType="email-address" autoComplete="email" />
            <CaixaDosTermos marcado={aceito} mudar={(v) => (setAceito(v), setErroTermos(''))} centro erro={erroTermos} />
            <View style={{ height: 12 }} />
          </>
        )}
        {etapa === 'codigo' && <SeisNumeros rotulo="Código" valor={codigo} mudar={digitar} codigo />}

        {!!aviso && etapa !== 'retomar' && <Text style={estilos.ajuda}>{aviso}</Text>}
        {etapa === 'retomar' && <Retomar cpf={cpf} aoEntrar={dentro} aoVoltar={() => setEtapa('codigo')} />}
        {!!erro && (
          <Text role="alert" style={estilos.erro}>
            {erro}
          </Text>
        )}

        {etapa === 'cpf' && (
          <>
            <Botao e={estilos} texto="Já tenho conta" acao={pedirCodigo} ocupado={enviando} />
            <View style={[estilos.campo, { marginTop: 12 }]}>
              <Botao e={botoes} texto="Criar conta" acao={criar} secundario />
            </View>
          </>
        )}
        {etapa === 'email' && (
          <>
            <Botao e={estilos} texto="Receber código" acao={pedirCodigo} ocupado={enviando} />
            <Pressable role="button" onPress={() => (setErro(''), setEtapa('cpf'))}>
              <Text style={estilos.link}>Já tenho conta</Text>
            </Pressable>
          </>
        )}
        {etapa === 'codigo' && (
          <>
            <Botao e={estilos} texto="Entrar" acao={() => entrar()} ocupado={enviando} />
            <Pressable role="button" onPress={criar}>
              <Text style={estilos.link}>Ainda não tenho conta</Text>
            </Pressable>
            <Pressable role="button" onPress={() => !enviando && pedirCodigo()}>
              <Text style={estilos.link}>Pedir outro código</Text>
            </Pressable>
            <Pressable role="button" onPress={() => (setErro(''), setAviso(''), setCodigo(''), setEtapa(criando ? 'email' : 'cpf'))}>
              <Text style={estilos.link}>{criando ? 'Corrigir o CPF ou o e-mail' : 'Corrigir o CPF'}</Text>
            </Pressable>
            <Pressable role="button" onPress={() => setEtapa('retomar')}>
              <Text style={estilos.link}>Perdi esse e-mail ou ele não é meu</Text>
            </Pressable>
          </>
        )}
        {etapa !== 'retomar' && (
          <View style={{ width: '100%', marginTop: 24 }}>
            <Suporte titulo="Não conseguiu entrar?" />
          </View>
        )}
        <QuemSomos />
      </View>
    </ScrollView>
  );
}

const estilos = StyleSheet.create({
  // Cresce até a tela e rola quando não cabe: no celular baixo e com o teclado aberto, nada fica cortado.
  fundo: { flex: 1, backgroundColor: cor.fundo },
  tela: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  marca: { fontFamily: letra.titulo, fontSize: 30, lineHeight: 33, fontWeight: letra.pesoTitulo, color: cor.tinta },
  marcaLinha: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  simbolo: { width: 48, height: 48 },
  titulo: { marginTop: 16, marginBottom: 16, fontFamily: letra.titulo, fontSize: 20, color: cor.tinta },
  coluna: { width: '100%', maxWidth: 360, alignItems: 'center' }, // no computador, os campos ficam na largura dos botões
  campo: { width: '100%', maxWidth: 360, marginBottom: 12 },
  rotulo: { fontFamily: letra.texto, fontSize: 16, color: cor.tinta, marginBottom: 4 },
  entrada: { backgroundColor: cor.placa, color: cor.tinta, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, padding: 12, fontFamily: letra.texto, fontSize: 18 },
  ajuda: { maxWidth: 360, fontFamily: letra.texto, fontSize: 15, color: cor.tinta, marginBottom: 12, textAlign: 'center' },
  erro: { maxWidth: 360, fontFamily: letra.texto, fontSize: 15, color: cor.erro, marginBottom: 12, textAlign: 'center' },
  botao: { width: '100%', maxWidth: 360, backgroundColor: cor.acao, minHeight: alvo.botao, justifyContent: 'center', borderRadius: raio.botao, padding: 14, alignItems: 'center' },
  ocupado: { opacity: 0.6 },
  textoBotao: { color: cor.sobreAcao, fontFamily: letra.texto, fontSize: 18, fontWeight: '600' },
  link: { minHeight: alvo.minimo, paddingVertical: 12, fontFamily: letra.texto, fontSize: 16, color: cor.acao, textDecorationLine: 'underline' },
});
