import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { chamar } from './api';
import { chavePublica } from './aparelho';
import { CampoPin, MeuAparelho } from './pin';
import { Botao, estilos as comuns } from './componentes';
import { Placa } from './pecas';
import { cor, letra, tamanho } from './tema';
import { porque } from './mensagem';
import * as br from './formatos';

// Formato de rota.nucleo.parceiro.meus_parceiros (rota/nucleo/test_parceiro.py).
type Parceiros = {
  aguardando: null | { parceiro: string; cnpj: string; titular: string; validade: string };
  parceiros: { parceiro: string; nome: string }[];
};

// Certificado enviado por uma certificadora parceira (#84): só vale depois que o titular confirma aqui.
export function CertificadoDoParceiro<T>(props: { aoConfirmar: (meuCertificado: T) => void }) {
  const [dados, setDados] = useState<Parceiros>();
  const [erro, setErro] = useState('');
  const [aparelho, setAparelho] = useState<MeuAparelho>();
  const [pin, setPin] = useState('');

  useEffect(() => {
    // Sem resposta (API desligada, conta sem CPF): a tela segue sem este bloco.
    chamar('rota.nucleo.parceiro.meus_parceiros').then(setDados, () => undefined);
    chamar('rota.nucleo.aparelho.meu_aparelho').then(setAparelho, () => undefined);
  }, []);

  async function agir(acao: () => Promise<void>) {
    setErro('');
    try {
      await acao();
    } catch (e) {
      setErro(porque(e));
    }
  }
  const confirmar = () =>
    agir(async () => {
      // Quem confirma passa a ser o aparelho que emite (#63).
      const pin_secret = pin || undefined;
      props.aoConfirmar(await chamar('rota.nucleo.parceiro.confirmar', { chave_aparelho: await chavePublica(true), pin_secret }));
      setPin('');
      setDados(await chamar('rota.nucleo.parceiro.meus_parceiros'));
    });
  const tirar = (parceiro: string) => agir(async () => setDados(await chamar('rota.nucleo.parceiro.tirar_permissao', { parceiro })));

  if (!dados || (!dados.aguardando && !dados.parceiros.length)) return null;
  const a = dados.aguardando;
  return (
    <Placa titulo="Certificado enviado pela certificadora">
      {!!a && (
        <>
          <Text style={estilos.texto}>
            {`${a.parceiro} enviou o certificado de ${a.titular}, CNPJ ${br.documento(a.cnpj)}, válido até ${br.data(a.validade)}. Ele só vale depois que você confirmar.`}
          </Text>
          <CampoPin valor={pin} mudar={setPin} meu={aparelho} />
          <Botao texto="Confirmar certificado" acao={confirmar} />
        </>
      )}
      {dados.parceiros.map((p) => (
        <View key={p.parceiro} style={estilos.linha}>
          <Text style={estilos.texto}>{`${p.nome} pode enviar certificados para você.`}</Text>
          <Botao texto={`Tirar a permissão de ${p.nome}`} acao={() => tirar(p.parceiro)} secundario />
        </View>
      ))}
      {!!erro && (
        <Text role="alert" style={comuns.erro}>
          {erro}
        </Text>
      )}
    </Placa>
  );
}

// Mesmas medidas da tela Documentos: o texto é o do corpo da placa.
const estilos = StyleSheet.create({
  texto: { fontFamily: letra.texto, fontSize: tamanho.texto, lineHeight: 26, color: cor.tinta },
  linha: { width: '100%', gap: 8 },
});
