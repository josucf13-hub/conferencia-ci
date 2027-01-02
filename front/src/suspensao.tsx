import { useEffect, useState } from 'react';
import { StyleSheet, Text } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, estilos as comuns } from './componentes';
import { Placa } from './pecas';
import { data } from './formatos';
import { cor, letra, tamanho } from './tema';
import { porque } from './mensagem';

// Formato de rota.emissor.suspensao.minha_suspensao (rota/emissor/test_suspensao.py).
type Suspensao = {
  motivo: string;
  descricao: string;
  situacao: 'Suspenso' | 'Em recurso' | 'Mantida';
  recurso_ate: string;
  recurso: null | string;
  decidir_ate: null | string;
  decisao: null | string;
  pode_recorrer: boolean;
};


// Suspensão do Emitente (#71): o motivo, o que continua liberado e o recurso em até 7 dias.
export function SuspensaoDoEmitente() {
  const [s, setS] = useState<Suspensao | null>(null);
  const [texto, setTexto] = useState('');
  const [erro, setErro] = useState('');

  useEffect(() => {
    chamar('rota.emissor.suspensao.minha_suspensao').then((r) => setS(r.suspensao), () => undefined);
  }, []);

  async function recorrer() {
    setErro('');
    try {
      setS((await chamar('rota.emissor.suspensao.recorrer', { texto })).suspensao);
      setTexto('');
    } catch (e) {
      setErro(porque(e));
    }
  }

  if (!s) return null;
  return (
    <Placa titulo="Emissão suspensa">
      <Text style={estilos.texto}>Motivo: {s.motivo}.</Text>
      <Text style={estilos.texto}>{s.descricao}</Text>
      <Text style={estilos.texto}>Encerrar MDF-e, cancelar, fazer carta de correção e incluir condutor continuam liberados.</Text>
      {s.situacao === 'Em recurso' && <Text style={estilos.texto}>Recurso enviado. A plataforma decide até {data(s.decidir_ate as string)}.</Text>}
      {s.situacao === 'Mantida' && <Text style={estilos.texto}>Recurso negado. {s.decisao}</Text>}
      {s.pode_recorrer && (
        <>
          <Text style={estilos.texto}>Você pode recorrer até {data(s.recurso_ate)}.</Text>
          <Campo rotulo="Seu recurso" valor={texto} mudar={setTexto} linhas autoCapitalize="sentences" />
          <Botao texto="Enviar recurso" acao={recorrer} />
        </>
      )}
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
});
