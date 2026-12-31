// A Entidade vista por quem é membro ou quer ser (#118): a autorização, o convite e a suspensão dos benefícios.
// Filiação é dado sensível (LGPD, art. 5º, II): só a própria pessoa e a Entidade escolhida a veem.
import { useCallback, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, useAcao } from './componentes';
import { dia } from './frete';
import { Aviso, botoes, e, Marcar, Texto } from './pecas';
import { useAoVoltar } from './reler';
import { cor } from './tema';

/** A Entidade do link de convite. Ela só vem escolhida: quem autoriza e salva é a pessoa. */
export const doConvite = (codigo?: string): Promise<string | null> =>
  codigo ? chamar(`rota.nucleo.cadastro.entidade_do_convite?codigo=${encodeURIComponent(codigo)}`).then((r: { entidade: string | null }) => r.entidade) : Promise.resolve(null);

/** O consentimento específico e destacado (LGPD, art. 11, I). Nunca vem marcado. Mudou o texto, mude AUTORIZACAO em cadastro.py. */
export function AutorizarEntidade({ entidade, marcada, mudar }: { entidade: string; marcada: boolean; mudar: (v: boolean) => void }) {
  return (
    <View style={estilo.destaque}>
      <Texto>
        Fazer parte de uma Entidade pode ser um dado pessoal sensível. Usamos só para liberar os benefícios dela e calcular a parte da mensalidade que ela recebe. As Empresas e os outros caminhoneiros não veem. É opcional: sem Entidade, você trabalha do mesmo jeito. Para sair e retirar a autorização, escolha Sem Entidade quando quiser.
      </Texto>
      <Marcar texto={`Autorizo o Fechou Frete a guardar que escolhi ${entidade} e a mostrar isso a ela, com o meu nome.`} marcado={marcada} mudar={mudar} />
    </View>
  );
}

type Suspensao = {
  name: string; motivo: string; descricao: string; situacao: string; recurso_ate: string; decidir_ate?: string | null; resposta?: string | null; pode_recorrer: boolean;
};

/** Os benefícios suspensos pela Entidade: o motivo, o que continua e o recurso à plataforma. Fica dentro da placa do cadastro, na entrada do Frete. */
export function SuspensaoDaEntidade() {
  const [minha, setMinha] = useState<{ suspensao?: Suspensao | null; continua?: string }>();
  const [texto, setTexto] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const vez = useRef(0); // a leitura que começou antes do recurso não passa por cima dele
  useAoVoltar(useCallback(() => {
    const minhaVez = ++vez.current;
    return chamar('rota.frete.entidade.minha').then((lida) => minhaVez === vez.current && setMinha(lida), () => undefined);
  }, []));
  const recorrer = (suspensao: string) => agir(async () => {
    const novo = await chamar('rota.frete.entidade.recorrer', { suspensao, texto });
    vez.current++;
    setMinha(novo);
  });
  const s = minha?.suspensao;
  if (!s) return null;
  return (
    <View role="region" aria-label="Benefícios suspensos pela Entidade" style={estilo.suspensao}>
      <Text role="heading" aria-level={3} style={e.forte}>Benefícios suspensos pela Entidade</Text>
      <Texto>{minha.continua}</Texto>
      <Texto>{`Motivo: ${s.motivo}. ${s.descricao}`}</Texto>
      {s.situacao === 'Aberta' && !!s.decidir_ate && <Aviso tom="info" texto={`Recurso enviado. A plataforma decide até ${dia(s.decidir_ate)}.`} />}
      {s.situacao === 'Mantida' && <Aviso tom="aviso" texto={`A plataforma manteve a suspensão. ${s.resposta ?? ''}`} />}
      {s.pode_recorrer && (
        <>
          <Texto>{`Se discordar, recorra até ${dia(s.recurso_ate)}. Quem decide é a plataforma.`}</Texto>
          <Campo e={botoes} rotulo="Seu recurso contra a Entidade" valor={texto} mudar={setTexto} linhas />
          <Botao e={botoes} secundario texto="Enviar recurso contra a Entidade" ocupado={ocupado} acao={() => recorrer(s.name)} />
        </>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

const estilo = StyleSheet.create({
  destaque: { gap: 8, borderLeftWidth: 4, borderColor: cor.acao, paddingLeft: 12, marginBottom: 12 },
  suspensao: { gap: 12, borderTopWidth: 1, borderTopColor: cor.linha, paddingTop: 14 },
});
