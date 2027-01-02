// O telefone da outra parte (rota/frete/telefone.py): só com o Frete fechado, e só quando a pessoa pede. Não fica na cópia sem sinal.
import { useState } from 'react';
import { Linking, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, useAcao } from './componentes';
import * as br from './formatos';
import { Aviso, botoes, Placa, Texto } from './pecas';

type Contato = { quem: string; nome: string; telefone?: string | null };

export function Telefones({ frete }: { frete: string }) {
  const [tela, setTela] = useState<{ contatos: Contato[]; falta_o_meu: boolean }>();
  const [meu, setMeu] = useState('');
  const { agir, ocupado, erro } = useAcao();
  const ver = () => chamar('rota.frete.telefone.ver', { frete }).then(setTela);
  return (
    <Placa titulo="Telefone">
      {!tela && <Botao e={botoes} secundario texto="Ver o telefone para combinar" ocupado={ocupado} acao={() => agir(ver)} />}
      {tela?.contatos.map((c) => (
        <View key={c.quem}>
          <Texto>{`${c.quem}: ${c.nome}`}</Texto>
          {c.telefone
            ? <Botao e={botoes} secundario texto={`Ligar para ${br.telefone(c.telefone)}`} acao={() => void Linking.openURL(`tel:+55${c.telefone}`)} />
            : <Texto apoio>Ainda não informou o telefone.</Texto>}
        </View>
      ))}
      {!!tela && <Texto apoio>Use só para este Frete. O telefone some 7 dias depois do fim, ou quando acabar a última pendência. Alguém usou mal o seu número? Conte em Eu, Pedir ajuda.</Texto>}
      {!!tela?.falta_o_meu && (
        <>
          <Aviso tom="aviso" texto="A sua Empresa ainda não tem telefone aqui, e a outra parte não consegue ligar." />
          <Campo e={botoes} rotulo="Telefone da sua Empresa, com DDD" formato="celular" valor={meu} mudar={setMeu} />
          <Botao e={botoes} texto="Guardar o telefone" ocupado={ocupado} acao={() => agir(() => chamar('rota.frete.telefone.informar', { telefone: meu }).then(ver))} />
        </>
      )}
      <Aviso texto={erro} />
    </Placa>
  );
}
