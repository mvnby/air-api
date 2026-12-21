from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from num2words import num2words

from modules.documents.application.logistics_rows import build_logistics_rows
from modules.documents.domain.waybill_composition import WaybillComposition

from services.google_service import get_google_service
from services.documents.base import BaseDocumentStrategy, TEMPLATES, DOC_NAMES
from models import CustomerContract, OrderDocument

class LogisticsSheetStrategy(BaseDocumentStrategy):
    """Strategy for TN-2 and TTN-1 using Google Sheets API."""


    async def generate(
        self,
        doc_type: str,
        *,
        template_id: Optional[str] = None,
        waybill_composition: WaybillComposition | None = None,
        doc_number: Optional[str] = None,
        document_date: Optional[datetime] = None,
        base_document: Optional[OrderDocument] = None,
        base_customer_contract: Optional[CustomerContract] = None,
    ) -> str:
        if not self.order:
            await self.fetch_order()
        if not self.order: return "Order not found"

        template_id = template_id or TEMPLATES.get(doc_type)
        replacements = await self._prepare_base_variables(
            doc_number=doc_number,
            doc_type=doc_type,
            document_date=document_date,
            base_document=base_document,
            base_customer_contract=base_customer_contract,
        )
        
        # Add TTN specific empty placeholders if TTN-1
        if doc_type == "ttn1":
             replacements.update({
                 "{{car_model}}": "-",
                 "{{car_number}}": "-",
                 "{{driver_name}}": "-",
                 "{{carrier}}": "-"
             })

        # Calculate Totals & Rows
        table_rows, totals = self._prepare_sheet_data(doc_type, waybill_composition)
        
        # Enriched Replacements with Totals
        replacements.update(totals)
        self._append_placeholder_aliases(replacements)
        
        doc_title = f"{DOC_NAMES.get(doc_type, 'Док')} {doc_number or f'#{self.order.id}'} {replacements.get('{{client_name}}', '')}"
        
        # Config Map
        config = self._get_sheet_config(doc_type)
        
        return get_google_service().generate_sheet(
            template_id, 
            doc_title, 
            replacements, 
            table_rows, 
            start_cell_addr=config['start_addr'], 
            target_sheet_name=config['sheet_name'],
            merge_cols=config['merge_list'],
            draw_borders=True,
            sheet_format_ranges=config.get('format_ranges'),
        )

    def _get_sheet_config(self, doc_type: str) -> dict:
        if doc_type == "ttn1":
            return {
                "start_addr": "B22",
                "sheet_name": "ТТН-1",
                # 0:Name, 1:Unit, 2:Qty, 3:Price, 4:Cost, 5:Rate, 6:VAT, 7:Sum, 8:Seat, 9:Mass, 10:Note
                "col_map": {
                    0: 'B', 1: 'J', 2: 'K', 3: 'L', 4: 'N',
                    5: 'R', 6: 'S', 7: 'U', 8: 'W', 9: 'Y', 10: 'AA'
                },
                "merge_list": [
                    (1, 9),      # B-I (Name)
                    (11, 13),    # L-M (Price)
                    (13, 17),    # N-Q (Cost)
                    (18, 20),    # S-T (VAT Sum)
                    (20, 22),    # U-V (Total w/VAT)
                    (22, 24),    # W-X (Seats)
                    (24, 26),    # Y-Z (Mass)
                    (26, 30)     # AA-AD (Note)
                ],
                "format_ranges": [
                    {"cols": (1, 9), "alignment": "LEFT", "rows": "body", "wrap_strategy": "WRAP"},
                    {"cols": (1, 9), "alignment": "CENTER", "rows": "footer"},
                    {"cols": (9, 10), "alignment": "CENTER"},
                    {"cols": (10, 11), "alignment": "RIGHT"},
                    {"cols": (11, 17), "alignment": "RIGHT"},
                    {"cols": (17, 18), "alignment": "CENTER", "wrap_strategy": "WRAP"},
                    {"cols": (18, 26), "alignment": "RIGHT"},
                    {"cols": (26, 30), "alignment": "CENTER"},
                ],
            }
        else:
             # TN-2
             return {
                "start_addr": "B19",
                "sheet_name": "ТН-2",
                # 0:Name, 1:Unit, 2:Qty, 3:Price, 4:Cost, 5:Rate, 6:VAT, 7:Sum, 8:Note
                "col_map": {
                    0: 'B', 1: 'J', 2: 'K', 3: 'L', 4: 'O', 
                    5: 'S', 6: 'T', 7: 'W', 8: 'AA'
                },
                "merge_list": [
                    (1, 9), (11, 14), (14, 18), 
                    (19, 22), (22, 26), (26, 30)
                ],
                "format_ranges": [
                    {"cols": (1, 9), "alignment": "LEFT", "rows": "body", "wrap_strategy": "WRAP"},
                    {"cols": (1, 9), "alignment": "CENTER", "rows": "footer"},
                    {"cols": (9, 10), "alignment": "CENTER"},
                    {"cols": (10, 11), "alignment": "RIGHT"},
                    {"cols": (11, 18), "alignment": "RIGHT"},
                    {"cols": (18, 19), "alignment": "CENTER", "wrap_strategy": "WRAP"},
                    {"cols": (19, 26), "alignment": "RIGHT"},
                    {"cols": (26, 30), "alignment": "CENTER"},
                ],
            }

    def _prepare_sheet_data(self, doc_type: str, composition: WaybillComposition | None = None) -> Tuple[List[List[str]], Dict[str, str]]:
        table_rows = []
        is_ttn1 = (doc_type == "ttn1")
        config = self._get_sheet_config(doc_type)
        col_map = config['col_map']
        start_col = config['start_addr'][0] # 'B'

        total_qty = 0
        total_cost_net = Decimal(0)
        total_cost_gross = Decimal(0)
        total_weight = 0.0
        
        for component in build_logistics_rows(self.order.product_links, composition):
            title = self._format_title_with_country(component["line.title"], component["line.country"])
            unit = component["line.unit"]
            qty = int(component["line.quantity"])
            price = Decimal(component["line.unit_price"])
            cost = Decimal(component["line.amount"])

            # VAT Logic: Hardcoded "без НДС" for now based on original code.
            cost_with_vat = cost
            vat_rate = "без НДС"

            row_logical = [
                title,                  # 0
                unit,                   # 1
                str(qty),               # 2
                f"{price:.2f}",         # 3
                f"{cost:.2f}",          # 4
                vat_rate,               # 5
                "-",                    # 6
                f"{cost_with_vat:.2f}", # 7
            ]

            if is_ttn1:
                row_logical.extend([str(qty), "0.00", "X"]) # 8, 9, 10 (Seats, Mass, Note)
            else:
                row_logical.append("X") # 8 (Note)

            sparse_row = self._build_sparse_row(row_logical, col_map, start_col)
            table_rows.append(sparse_row)

            total_qty += qty
            total_cost_net += cost
            total_cost_gross += cost_with_vat

        for link in self.order.product_links:
            specs = getattr(link.product, "specs", None) or {}
            weight = specs.get("weight") or specs.get("weight_net") or specs.get("вес")
            try:
                total_weight += float(weight or 0) * link.quantity
            except (TypeError, ValueError):
                pass

        # Total Row
        if table_rows:
            total_logical = [
                "ИТОГО", "x", str(total_qty), "x", 
                f"{total_cost_net:.2f}", "x", 
                "-", f"{total_cost_gross:.2f}"
            ]
            if is_ttn1:
                 total_logical.extend([str(total_qty), "0.00", "X"])
            else:
                 total_logical.append("X")
                 
            sparse_total = self._build_sparse_row(total_logical, col_map, start_col)
            table_rows.append(sparse_total)

        amount_words = self._amount_in_words(total_cost_gross)
        totals_map = {
            "{{total_amount}}": f"{total_cost_gross:.2f}",
            "{{total_amount_in_words}}": amount_words,
            "{{sum_word}}": amount_words,
            "{{total_qty}}": str(total_qty),
            "{{total_vat}}": "0.00",
            "{{total_with_vat_words}}": amount_words,
            "{{total_qty_words}}": num2words(total_qty, lang='ru'),
            "{{total_weight}}": f"{total_weight:.2f}",
            "{{total_weight_words}}": num2words(total_weight, lang='ru')
        }
        
        # Services Sum Words (For Footer if needed, though usually TN2/TTN are products only)
        # But we should preserve the logic just in case
        total_services_sum = sum(l.price * l.quantity for l in self.order.service_links)
        try:
             services_word_val = num2words(total_services_sum, lang='ru', to='currency', currency='RUB')
        except Exception:
             services_word_val = f"{total_services_sum:.2f}"
        
        totals_map["{{total_services_word}}"] = services_word_val.capitalize()

        return table_rows, totals_map

    @staticmethod
    def _format_title_with_country(title: str, country: str) -> str:
        cleaned_title = title.strip() or "Товар"
        normalized_title = cleaned_title.lower().replace("ё", "е")
        if "страна происх" in normalized_title:
            return cleaned_title
        cleaned_country = country.strip()
        if not cleaned_country:
            return cleaned_title
        return f"{cleaned_title},\nстрана происх. {cleaned_country}"

    @staticmethod
    def _letter_to_index(letter: str) -> int:
        idx = 0
        for i, c in enumerate(reversed(letter.upper())):
            idx += (ord(c) - 64) * (26 ** i)
        return idx - 1

    @staticmethod
    def _build_sparse_row(logical_values: List[str], col_map: Dict[int, str], start_col_letter: str) -> List[str]:
        start_idx = LogisticsSheetStrategy._letter_to_index(start_col_letter)
        
        # Determine max index needed
        max_idx = start_idx
        indices = {}
        for logical_idx, letter in col_map.items():
            abs_idx = LogisticsSheetStrategy._letter_to_index(letter)
            indices[logical_idx] = abs_idx
            if abs_idx > max_idx: max_idx = abs_idx
            
        row_len = max_idx - start_idx + 1
        sparse_row = [""] * row_len
        
        for logical_idx, val in enumerate(logical_values):
            if logical_idx in indices:
                # Calculate relative position from start_col
                rel_idx = indices[logical_idx] - start_idx
                if 0 <= rel_idx < row_len:
                    sparse_row[rel_idx] = val
                    
        return sparse_row
