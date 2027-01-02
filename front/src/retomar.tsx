import * as DocumentPicker from 'expo-document-picker';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar } from './api';
import { chavePublica } from './aparelho';
import { Botao, Campo, Opcao, SeisNumeros } from './componentes';
import { alvo, cor, letra, raio } from './tema';
import { Suporte } from './suporte';
import { porque } from './mensagem';

type Prova = 'certificado' | 'arquivo de chaves';

// "Perdi esse e-mail ou ele não é meu" (#63): o dono do CPF retoma a conta sem estar logado, com o A1 (CPF dele como
// responsável) ou com o arquivo de chaves do PES, e confirma o e-mail novo com o código que chega nele. Só
// então passa a receber os códigos ali: um e-mail digitado errado não troca a conta.
export function Retomar(props: { cpf: string; aoEntrar: (situacao: string) => Promise<void>; aoVoltar: () => void }) {
  const [prova, setProva] = useState<Prova>('certificado');
  const [pelaCnta, setPelaCnta] = useState(false); // o arquivo de chaves só existe com o caminho da CNTA aberto
  useEffect(() => {
    chamar('rota.nucleo.cadastro.caminhos').then((c: { caminho: string; aberto: boolean }[]) => setPelaCnta(c.some((x) => x.caminho === 'CNTA' && x.aberto)), () => undefined);
  }, []);
  const [email, setEmail] = useState('');
  const [arquivo, setArquivo] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [erro, setErro] = useState('');
  const [enviando, setEnviando] = useState(false);
  const [destino, setDestino] = useState('');
  const [codigo, setCodigo] = useState('');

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

  async function escolher() {
    // shortcut: o base64 do seletor só existe na web (o app sai por build:web); no nativo, ler com expo-file-system.
    const escolha = await DocumentPicker.getDocumentAsync({ base64: true });
    const a = escolha.assets?.[0];
    if (a?.base64) setArquivo({ nome: a.name, base64: a.base64.split(',').pop() as string });
  }

  // O arquivo e a senha vão só no corpo do POST; os nomes em inglês fazem o Frappe mascarar no traceback.
  // Este aparelho passa a ser o que emite: vai só a chave pública do par guardado no navegador, e o código
  // só vale com ela.
  const retomar = () =>
    agir(async () => {
      const segredo = prova === 'certificado' ? { pfx_secret: arquivo?.base64, password: senha } : { arquivo_secret: arquivo?.base64 };
      const r = await chamar('rota.nucleo.retomada.retomar', { cpf: props.cpf, email, ...segredo, chave_aparelho: await chavePublica(true) });
      setArquivo(undefined);
      setSenha('');
      setCodigo('');
      setDestino(r.destino);
    });

  const confirmar = () =>
    agir(async () => {
      const r = await chamar('rota.nucleo.retomada.confirmar', { cpf: props.cpf, codigo, chave_aparelho: await chavePublica(true) });
      await props.aoEntrar(r.situacao);
    });

  if (destino)
    return (
      <View style={estilos.bloco}>
        <Text style={estilos.texto}>
          Enviamos um código para {destino}. Ele vale por 10 minutos. A conta só passa para você quando você digitar o código aqui.
        </Text>
        <SeisNumeros rotulo="Código" valor={codigo} mudar={setCodigo} codigo />
        {/* O PIN de quem estava na conta é apagado (#63). */}
        <Text style={estilos.texto}>O PIN antigo, se havia, deixa de valer. Depois de entrar, você pode ligar outro em Eu.</Text>
        {!!erro && (
          <Text role="alert" style={estilos.erro}>
            {erro}
          </Text>
        )}
        <Botao e={estilos} texto="Confirmar o e-mail" acao={confirmar} ocupado={enviando} />
        <Pressable role="button" onPress={() => setDestino('')}>
          <Text style={estilos.link}>Corrigir o e-mail</Text>
        </Pressable>
      </View>
    );

  return (
    <View style={estilos.bloco}>
      <Text style={estilos.texto}>
        Se outra pessoa cadastrou o seu CPF com o e-mail dela, prove que o CPF é seu e diga o seu e-mail. Depois do código que chega
        nele, a conta passa para você e quem estava nela é desconectado.
      </Text>
      {pelaCnta ? (
        <>
          <Opcao e={estilos} texto="Tenho o certificado A1 do meu CNPJ" marcada={prova === 'certificado'} aoEscolher={() => setProva('certificado')} />
          <Opcao e={estilos} texto="Tenho o arquivo de chaves do PES" marcada={prova === 'arquivo de chaves'} aoEscolher={() => setProva('arquivo de chaves')} />
        </>
      ) : (
        <Text style={estilos.texto}>A prova é o certificado A1 do seu CNPJ.</Text>
      )}
      <Suporte titulo={`${pelaCnta ? 'Não tem nenhum dos dois?' : 'Não tem?'} Fale com o suporte`} />
      <Botao e={estilos} texto={arquivo ? `Arquivo: ${arquivo.nome}` : prova === 'certificado' ? 'Escolher arquivo .pfx' : 'Escolher o arquivo de chaves'} acao={escolher} />
      {prova === 'certificado' && <Campo e={estilos} rotulo="Senha do certificado" valor={senha} mudar={setSenha} secreto autoComplete="off" keyboardType="default" />}
      <Campo e={estilos} rotulo="Seu e-mail" valor={email} mudar={setEmail} keyboardType="email-address" autoComplete="email" />
      {!!erro && (
        <Text role="alert" style={estilos.erro}>
          {erro}
        </Text>
      )}
      <Botao e={estilos} texto="Retomar a conta" acao={retomar} ocupado={enviando} />
      <Pressable role="button" onPress={props.aoVoltar}>
        <Text style={estilos.link}>Voltar</Text>
      </Pressable>
    </View>
  );
}

// Mesmas medidas da tela Entrar.
const estilos = StyleSheet.create({
  bloco: { width: '100%', alignItems: 'center' },
  texto: { fontFamily: letra.texto, fontSize: 15, color: cor.tinta, marginBottom: 8 },
  campo: { width: '100%', marginBottom: 12 },
  entrada: { backgroundColor: cor.placa, color: cor.tinta, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, padding: 12, fontFamily: letra.texto, fontSize: 18 },
  opcao: { width: '100%', borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, padding: 12, marginBottom: 8 },
  marcada: { borderColor: cor.acao, borderWidth: 2 },
  erro: { fontFamily: letra.texto, fontSize: 15, color: cor.erro, marginBottom: 12, textAlign: 'center' },
  link: { fontFamily: letra.texto, fontSize: 16, color: cor.acao, textDecorationLine: 'underline', marginVertical: 8 },
  botao: { width: '100%', backgroundColor: cor.acao, minHeight: alvo.botao, justifyContent: 'center', borderRadius: raio.botao, padding: 14, alignItems: 'center', marginTop: 8 },
  textoBotao: { color: cor.sobreAcao, fontFamily: letra.texto, fontSize: 18, fontWeight: '600' },
});
