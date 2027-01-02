import { Link, Redirect, router, useLocalSearchParams, type Href } from 'expo-router';
import { useEffect, useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { alvo, anima, cor, letra, raio } from '../tema';

import { chamar as chamarApi } from '../api';
import { mudarPapel } from '../papel';
import { assumirAparelho } from '../rascunho-guardado';
import { Retomar } from '../retomar';
import { Botao, Campo, SeisNumeros } from '../componentes';
import { EntrarNoApp } from '../entrar-no-app';
import { erroDoDocumento } from '../formatos';
import { LinksLegais } from '../links-legais';
import { MARCA } from '../identidade';
import { marcarSessao } from '../sinal';
import { porque } from '../mensagem';
import { botoes } from '../pecas';
import { SO_NOTA } from '../servidor';
import { QuemSomos, Suporte } from '../suporte';
import { CaixaDosTermos, conferirTermos } from '../termos';

const EXCLUIDA = 'Conta excluída. Para usar o app de novo, entre com o CPF: a conta começa do zero.';
type Etapa = 'app' | 'cpf' | 'email' | 'codigo' | 'retomar' | 'dentro';

const chamar = (metodo: string, corpo: Record<string, string>) => chamarApi(`rota.nucleo.entrar.${metodo}`, corpo);

// Quem abriu o Desk neste navegador (rota/web.py): entrar no app troca a sessão, então a tela avisa antes.
const rota = (globalThis as { rota?: { csrf?: string | null; desk?: string | null } }).rota;
const desk = rota?.desk;
// Abriu o app já nesta tela com a sessão valendo. Vale uma vez: se ela vencer com o app aberto, esta tela pede o código.
let jaDentro = Boolean(rota?.csrf && !desk && globalThis.location?.pathname.endsWith('/entrar'));

export default function Entrar() {
  const [etapa, setEtapa] = useState<Etapa>(EntrarNoApp ? 'app' : 'cpf');
  const [cpf, setCpf] = useState('');
  const [email, setEmail] = useState('');
  const [codigo, setCodigo] = useState('');
  const [verificada, setVerificada] = useState(false);
  const [erro, setErro] = useState('');
  const [erroCpf, setErroCpf] = useState('');
  const [erroEmail, setErroEmail] = useState('');
  const [erroTermos, setErroTermos] = useState('');
  const [enviando, setEnviando] = useState(false);
  const [criando, setCriando] = useState(false); // na etapa do código, de que botão a pessoa veio
  const [aceito, setAceito] = useState(false);
  // O link da Nota preparada (#88) aberto antes do login: depois de entrar, volta para ele.
  // `entrega` e `convite` são os links de quem recebe a carga e do Motorista. Sem código, `entrega` é a lista dele.
  // `app`: a página foi aberta pelo app instalado, com o pedido do OAuth 2 (servidor.native.ts, #99).
  // `entidade`: o código do link de convite de uma Entidade (#118).
  // `volta`: a tela em que a sessão acabou (sessao.tsx).
  const { preparada, entrega, convite, app, entidade, excluida, volta } = useLocalSearchParams<{ preparada?: string; entrega?: string; convite?: string; app?: string; entidade?: string; excluida?: string; volta?: string }>();
  const doLink = !!preparada || !!convite || entrega !== undefined;
  const frete = (globalThis as { rota?: { frete?: boolean } }).rota?.frete;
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

  // O link que trouxe a pessoa: a Nota preparada, o convite de motorista ou a entrega. Sem ele, a tela de antes ou o Início.
  const doConvite =
    preparada ? `/preparada?c=${encodeURIComponent(preparada)}`
    : convite ? `/frete/motorista?convite=${encodeURIComponent(convite)}`
    : entrega !== undefined ? `/frete/entrega${entrega ? `?c=${encodeURIComponent(entrega)}` : ''}`
    : undefined;
  const daqui = volta && /^\/(?![/\\])/.test(volta) ? (volta as Href) : undefined; // só endereço do próprio app
  const destino = () => (doConvite ?? daqui ?? '/inicio') as Href;
  useEffect(() => {
    // O login pedido pelo app instalado passa sempre pelo código; o convite da Entidade ainda tem uma escolha a fazer.
    if (jaDentro && !app) entidade ? setEtapa('dentro') : router.replace(destino());
    jaDentro = false;
  }, []);

  // Sem `situacao`: o app instalado entrou e ainda pergunta ao servidor se a conta é verificada.
  async function dentro(situacao?: string) {
    // Antes de qualquer outra coisa: se os Termos falharem, o que era de outra pessoa já saiu do aparelho.
    const eraDeOutra = await assumirAparelho();
    await conferirTermos(aceito);
    marcarSessao(true);
    if (!app && !entidade) {
      // Outra pessoa usava este aparelho: página nova, para nenhuma tela dela continuar aberta por baixo.
      if (eraDeOutra) return globalThis.location.replace(`/emissor${doConvite ?? '/inicio'}`);
      if (!EntrarNoApp) {
        // A tela de antes ainda está montada, com o que foi preenchido. Se o app foi fechado no meio, ela abre de novo.
        if (!doConvite && daqui && router.canGoBack()) return router.back();
        return router.replace(destino());
      }
    }
    setVerificada(situacao === 'Verificada');
    setAviso(
      !situacao || situacao === 'Verificada'
        ? 'Você entrou.'
        : 'Você entrou. Conta não verificada: ela passa a verificada quando o certificado for aceito ou o vínculo com o PAA ficar ativo.',
    );
    setEtapa('dentro');
  }

  // O app da Nota (#126) abre pela emissão; o do Frete e a web, pelo cadastro.
  const cadastro = (
    <Link href={entidade ? { pathname: '/documentos', params: { entidade } } : '/documentos'} style={estilos.link}>
      {entidade ? 'Continuar o cadastro de caminhoneiro com o convite' : 'Continuar o cadastro'}
    </Link>
  );

  const entrar = (numeros = codigo) =>
    agir(async () => {
      const { situacao } = await chamar('entrar', { cpf, codigo: numeros });
      mudarPapel(); // a primeira leitura diz o de quem entrou
      await dentro(situacao);
    });
  // O sexto número já entra; o botão fica para tentar de novo.
  const digitar = (numeros: string) => {
    setCodigo(numeros);
    if (numeros.length === 6 && numeros !== codigo && !enviando) entrar(numeros);
  };

  return (
    <ScrollView style={estilos.fundo} contentContainerStyle={estilos.tela} keyboardShouldPersistTaps="handled">
      <View style={estilos.marcaLinha}>
        <Image source={MARCA.simbolo} style={[estilos.simbolo, anima.carimbo]} aria-hidden accessible={false} />
        <Text style={estilos.marca}>{MARCA.linhas}</Text>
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
        {etapa === 'app' && EntrarNoApp && <EntrarNoApp aoEntrar={dentro} aoSair={() => setEtapa('app')} />}
        {etapa !== 'dentro' && etapa !== 'app' && (
          <Campo rotulo="CPF" formato="cpf" valor={cpf} mudar={(v) => (setCpf(v), setErroCpf(''))} erro={erroCpf} autoComplete="off" editable={etapa === 'cpf' || etapa === 'email'} />
        )}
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
        {/* O toque faz o navegador aceitar voltar ao app, e é a confirmação da pessoa. O servidor aceita uma vez. */}
        {etapa === 'dentro' && !!app && (
          <Botao e={estilos} texto="Voltar ao app" acao={() => globalThis.location.assign(`/api/method/frappe.integrations.oauth2.authorize?${app}`)} />
        )}
        {/* Só no app instalado e no convite da Entidade: no navegador, quem entra segue direto (`dentro`). */}
        {etapa === 'dentro' && !app && (
          <>
            {preparada ? (
              <Link href={{ pathname: '/preparada', params: { c: preparada } }} style={estilos.link}>
                Abrir a Nota preparada que a Empresa mandou
              </Link>
            ) : null}
            {entrega !== undefined && (
              <Link href={{ pathname: '/frete/entrega', params: entrega ? { c: entrega } : {} }} style={estilos.link}>
                Abrir a entrega que eu vou receber
              </Link>
            )}
            {!!convite && (
              <Link href={{ pathname: '/frete/motorista', params: { convite } }} style={estilos.link}>
                Abrir o convite de motorista
              </Link>
            )}
            {/* Conta verificada vai direto ao Início; a não verificada lê o aviso e escolhe abaixo. */}
            {!doLink && !entidade && verificada ? <Redirect href="/inicio" /> : null}
            {!SO_NOTA && cadastro}
            {!!entidade && (
              <Link href={{ pathname: '/empresa', params: { entidade } }} style={estilos.link}>
                Continuar o cadastro da Empresa com o convite
              </Link>
            )}
            <Link href="/nota" style={estilos.link}>
              Criar nota
            </Link>
            <Link href="/notas" style={estilos.link}>
              Minhas notas
            </Link>
            {SO_NOTA && cadastro}
            {/* "Frete ligado" no Desk (#92). A trava é do servidor; aqui só some a entrada. */}
            {frete && (
              <>
                <Link href="/frete" style={estilos.link}>
                  Frete
                </Link>
                <Link href="/entidade" style={estilos.link}>
                  Administro uma Entidade
                </Link>
              </>
            )}
            <Link href="/contador" style={estilos.link}>
              Sou contador
            </Link>
            <Link href="/chamados" style={estilos.link}>
              Ajuda e chamados
            </Link>
            <Link href="/eu" style={estilos.link}>
              Eu
            </Link>
          </>
        )}
        {etapa !== 'retomar' && etapa !== 'dentro' && (
          <View style={{ width: '100%', marginTop: 24 }}>
            <Suporte titulo="Não conseguiu entrar?" />
          </View>
        )}
        <QuemSomos />
      </View>
      <View style={{ marginTop: 24 }}>
        <LinksLegais />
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
