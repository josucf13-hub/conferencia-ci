// A CNH de quem dirige (#92, #112): o Caminhoneiro informa na entrada do Frete, e o Motorista na tela dele.
import { useState } from 'react';
import { View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, Escolha, useAcao } from './componentes';
import { Aviso, botoes, daEscolha } from './pecas';
import { CampoData } from './data';

export type Cnh = { numero: string; categoria: string; validade: string };
const CATEGORIAS = Object.fromEntries(['B', 'AB', 'C', 'AC', 'D', 'AD', 'E', 'AE'].map((c) => [c, c]));

export function FormularioDaCnh<T>({ cnh, emOrdem, depois }: { cnh?: Cnh | null; emOrdem?: boolean; depois: (resposta: T) => unknown }) {
  const [campos, setCampos] = useState<Cnh>(cnh ?? { numero: '', categoria: '', validade: '' });
  const { erro, ocupado, agir } = useAcao();
  const salvar = () => agir(async () => void (await depois(await chamar('rota.frete.cadastro.salvar_cnh', campos))));
  return (
    <View style={{ gap: 14 }}>
      <Campo e={botoes} rotulo="Número de registro da CNH" valor={campos.numero} mudar={(numero) => setCampos({ ...campos, numero })} keyboardType="number-pad" />
      <Escolha e={daEscolha} rotulo="Categoria" opcoes={CATEGORIAS} valor={campos.categoria} mudar={(categoria) => setCampos({ ...campos, categoria })} />
      <CampoData e={botoes} rotulo="Validade (dia/mês/ano)" valor={campos.validade} mudar={(validade) => setCampos({ ...campos, validade })} />
      <Botao e={botoes} secundario={emOrdem} texto={emOrdem ? 'Trocar a CNH' : 'Conferir a CNH'} acao={salvar} ocupado={ocupado} />
      <Aviso texto={erro} />
    </View>
  );
}
