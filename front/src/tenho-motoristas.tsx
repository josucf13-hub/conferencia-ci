// A conta de Empresa. O CNPJ que não é de MEI já nasce uma, sem pergunta (rota/nucleo/empresa.py, decidir). O MEI só passa a ter
// motoristas por este link, em Eu.
import { router } from 'expo-router';

import { chamar } from './api';
import { ComPergunta } from './com-pergunta';
import { API, para, proximoPasso, useAgir, type Minha } from './empresa/comum';
import { cadastroMudou } from './para-emitir';
import { Aviso, Recolhido, Texto } from './pecas';

/** Se o CNPJ da pessoa virou Empresa, leva ao que falta nela. Devolve se levou. */
export async function irParaAEmpresa() {
  const minha: Minha | undefined = await chamar(`${API}minha`);
  if (!minha?.empresa) return false;
  cadastroMudou();
  router.replace(proximoPasso(minha)?.href ?? '/empresa');
  return true;
}

export function TenhoMotoristas() {
  const { agir, erro } = useAgir('dados');
  const virar = async () => {
    let minha: Minha | undefined;
    const certo = await agir(async () => void (minha = await chamar(`${API}criar`, {})));
    // Quem trouxe o cadastro pronto só precisa dos motoristas.
    if (certo) router.replace(proximoPasso(minha)?.href ?? para('motoristas'));
  };
  return (
    <Recolhido titulo="Tenho motoristas">
      <Texto>Cadastre quem dirige e os outros caminhões, e escolha os dois em cada Nota.</Texto>
      <Aviso texto={erro} />
      <ComPergunta
        botao
        nome="Passar a ter motoristas"
        depois="A sua conta passa a ser de Empresa. O caminhão, o seguro, o PIX e as Notas vão junto, e você entra como motorista. Não dá para voltar atrás pelo app."
        acao={virar}
      />
    </Recolhido>
  );
}
