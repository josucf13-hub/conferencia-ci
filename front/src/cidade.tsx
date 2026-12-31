// O campo de cidade com a lista do IBGE: três letras já mostram as cidades, e o toque preenche a cidade e a UF. Sem
// resposta (sem internet), segue como campo de texto, e o servidor confere ao salvar.
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { chamar } from './api';
import { Campo } from './componentes';
import { LinhaLink } from './pecas';

type Cidade = { municipio: string; uf: string };

export function CampoCidade({ uf, escolher, ...campo }: Parameters<typeof Campo>[0] & { uf?: string | null; escolher: (municipio: string, uf: string) => void }) {
  const [digitado, setDigitado] = useState(''); // só o que a pessoa digita abre a lista, não o que o app preencheu
  const [achadas, setAchadas] = useState<Cidade[]>([]);
  useEffect(() => {
    setAchadas([]);
    if (digitado.trim().length < 3) return;
    let vale = true;
    const espera = setTimeout(async () => {
      const lista = await chamar(`rota.nucleo.municipios.buscar?${new URLSearchParams({ texto: digitado, uf: uf ?? '' })}`).catch(() => []);
      if (vale && Array.isArray(lista)) setAchadas(lista);
    }, 250);
    return () => {
      vale = false;
      clearTimeout(espera);
    };
  }, [digitado, uf]);
  return (
    <View>
      <Campo {...campo} mudar={(v) => (setDigitado(v), campo.mudar(v))} />
      {achadas.map((c) => (
        <LinhaLink key={`${c.municipio}${c.uf}`} icone="map-pin" titulo={`${c.municipio} (${c.uf})`} acao={() => (setDigitado(''), escolher(c.municipio, c.uf))} />
      ))}
    </View>
  );
}
