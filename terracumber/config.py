"""Manage HCL files as configuration files"""
from terracumber import hcl_loader


def read_config(path):
    """Return a dictionary with all the variables from a HCL file"""
    config = {}
    with open(path, 'r', encoding='utf-8') as cfg:
        hcl_data = hcl_loader.load(cfg)
        if 'variable' not in hcl_data.keys():
            return config
        for var_block in hcl_data['variable']:
            for var_name, var_attributes in var_block.items():
                try:
                    value = var_attributes['default']
                    if value is None:
                        config[var_name] = 'null'
                    else:
                        config[var_name] = value
                except (KeyError, TypeError):
                    # KeyError: no 'default' defined (e.g. SCC_USER)
                    # TypeError: the variable is not a block of attributes
                    pass
    return config
