import unittest
from unittest.mock import Mock, patch

from src.enrichment import _phone, lookup_cnpj, normalize_cnpj


class EnrichmentTests(unittest.TestCase):
    def test_normalize_cnpj_removes_formatting(self):
        self.assertEqual(normalize_cnpj("19.131.243/0001-97"), "19131243000197")

    def test_normalize_cnpj_rejects_wrong_length(self):
        with self.assertRaises(ValueError):
            normalize_cnpj("123")

    def test_phone_formats_brazilian_number(self):
        self.assertEqual(_phone("1123851939"), "(11) 23851939")

    @patch("src.enrichment.requests.get")
    def test_lookup_cnpj_normalizes_public_fields_and_excludes_cpf(self, get):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "cnpj": "19131243000197",
            "razao_social": "EMPRESA EXEMPLO",
            "nome_fantasia": "EXEMPLO",
            "descricao_situacao_cadastral": "ATIVA",
            "ddd_telefone_1": "1123851939",
            "qsa": [{
                "nome_socio": "PESSOA EXEMPLO",
                "qualificacao_socio": "Sócio",
                "cnpj_cpf_do_socio": "***000000**",
            }],
        }
        get.return_value = response
        result = lookup_cnpj("19.131.243/0001-97")
        self.assertEqual(result["telefone_publico"], "(11) 23851939")
        self.assertEqual(result["qsa"][0]["nome"], "PESSOA EXEMPLO")
        self.assertNotIn("cpf", result["qsa"][0])
        self.assertNotIn("cnpj_cpf_do_socio", result["qsa"][0])


if __name__ == "__main__":
    unittest.main()
