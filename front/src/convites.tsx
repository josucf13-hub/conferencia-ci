// O convite de uma Empresa, para a equipe ou para dirigir: o código do e-mail aceita, e este aparelho passa a ser o da pessoa.
import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { chavePublica } from './aparelho';
import { Botao, estilos, SeisNumeros } from './componentes';
import { porque } from './mensagem';
import { Aviso, botoes, Placa } from './pecas';

/** `pede_codigo`: o convite foi a outro e-mail, e só o código dele prova quem a Empresa convidou. */
export type Convite = { name: string; empresa: string; papel: string; pede_codigo?: boolean };

export function Convites({ convites, aoAceitar }: { convites?: Convite[]; aoAceitar: (c: Convite) => unknown }) {
  const [pedePin, setPedePin] = useState(false);
  const [pin, setPin] = useState('');
  const [codigos, setCodigos] = useState<Record<string, string>>({});
  const [erro, setErro] = useState('');
  const tem = Boolean(convites?.length);
  useEffect(() => {
    if (tem) chamar('rota.nucleo.aparelho.meu_aparelho').then((a) => setPedePin(Boolean(a?.pin)), () => undefined);
  }, [tem]);
  if (!tem) return null;

  const aceitar = async (c: Convite) => {
    setErro('');
    try {
      await chamar('rota.nucleo.empresa.aceitar', { membro: c.name, codigo: codigos[c.name] ?? '', chave_aparelho: await chavePublica(true), pin_secret: pin || undefined });
      setPin('');
      await aoAceitar(c);
    } catch (e) {
      setErro(porque(e));
    }
  };
  return (
    <Placa titulo="Convites">
      {/* Este aparelho passa a ser o da pessoa; quem ligou a proteção confirma com o PIN (63d). */}
      {pedePin ? <SeisNumeros rotulo="Seu PIN" valor={pin} mudar={setPin} secreto /> : null}
      {convites!.map((c) => (
        <View key={c.name} style={estilos.linha}>
          <Text style={estilos.rotulo}>
            {c.papel === 'Motorista' ? `${c.empresa} convidou você para ver no app as viagens em que dirige.` : `${c.empresa} convidou você como ${c.papel}.`}
          </Text>
          {c.pede_codigo === false ? null : <SeisNumeros rotulo={`Código do convite da ${c.empresa}`} ajuda="Está no e-mail do convite. Não chegou? Peça ao Gestor para convidar de novo." valor={codigos[c.name] ?? ''} mudar={(v) => setCodigos({ ...codigos, [c.name]: v })} />}
          <Botao e={botoes} texto={`Aceitar o convite da ${c.empresa}`} acao={() => aceitar(c)} />
        </View>
      ))}
      <Aviso texto={erro} />
    </Placa>
  );
}
