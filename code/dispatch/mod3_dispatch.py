# Function to determine the operation of the energy assets for the period.
import numpy as np
from disp_energy_balance import disp_energy_balance
from disp_energy_intrayearly import disp_energy_intrayearly
from disp_energy_scarcity import disp_energy_scarcity
from disp_infrastructure import disp_infrastructure
from disp_supply_limit import disp_supply_limit

def mod3_dispatch(dimensions, parameters, activities, technologies, profiles, policies, iP):

    # Extract Parameters
    nId = dimensions['nId']
    nTb = dimensions['nTb']
    nH = dimensions['nH']
    initialized_prices = activities.prices.initialized[:, iP]

    # Initialize prices
    prices_hourly = np.ones((nH, 1)) * initialized_prices

    # Supply limit + per-fuel scarcity price (experiment): reset every period
    technologies.balancers.supply_cap = np.full(nTb, np.inf)
    activities.supply_price = np.full(prices_hourly.shape[1], np.nan)
    activities.supply_base = prices_hourly.mean(axis=0).copy()

    # Call the iteration loop for the energy balance
    tech_use_hourly = np.zeros((nH, nTb))  # Preallocate (in units of activity)
    for iId in range(nId):

        # Call the energy balance for yearly activities
        print(f"--Solving the energy balance for the iteration: {iId + 1}...")
        _, tech_use_hourly = disp_energy_balance(
            dimensions, activities, technologies, profiles, tech_use_hourly, False, iP
        )
        tech_use_hourly, prices_hourly = disp_supply_limit(dimensions, activities, technologies, tech_use_hourly, prices_hourly, iP)

        # Call the intrayearly energy balance module
        print("--Solving the intrayear energy balance in the iteration loop...")
        tech_use_hourly, prices_hourly, tech_stock = disp_energy_intrayearly(
            dimensions, parameters, activities, technologies, profiles, policies, 
            tech_use_hourly, prices_hourly, iP, iId == nId - 1
        )

    # Call the energy balance to rebalance the dispatch
    print("--Solving the definitive energy balance to close the iteration loop ...")
    tech_use, tech_use_hourly = disp_energy_balance(
        dimensions, activities, technologies, profiles, tech_use_hourly, True, iP
    )
    tech_use_hourly, prices_hourly = disp_supply_limit(dimensions, activities, technologies, tech_use_hourly, prices_hourly, iP)
    tech_use, tech_use_hourly = disp_energy_balance(
        dimensions, activities, technologies, profiles, tech_use_hourly, False, iP
    )
    tech_use_hourly, prices_hourly = disp_supply_limit(dimensions, activities, technologies, tech_use_hourly, prices_hourly, iP, final=True)
    tech_use = np.sum(tech_use_hourly, axis=0)

    # Call the energy scarcity quantifying module
    print("--Quantifying the energy scarcity in the period ...")
    activities = disp_energy_scarcity(dimensions, activities, technologies, iP)

    # Call the infrastructure module
    print("--Calculating the infrastructure needs ...")
    tech_stock_infra, investments_infra, tech_stock, investments = disp_infrastructure(
        dimensions, activities, technologies, tech_use_hourly, tech_stock, iP
    )

    # Save Variables
    activities.prices.hourly[:, :, iP] = prices_hourly
    # CHECK: tech_use values slightly off in last few decimals compared to matlab. matlab values 467 amd 468 don't match (python 466 and 467).
    # This concerns small scale storage buffer - Final Gas, large scale storage buffer - Final gas
    # tech_use is derived from tech_use_hourly. tech_use_hourly is correct, so something must be going on in the summation.
    technologies.balancers.use.yearly[:, iP] = tech_use
    technologies.balancers.use.hourly[:, :, iP] = tech_use_hourly
    technologies.balancers.stocks.evolution[:, iP] = tech_stock
    technologies.balancers.investments[:, iP] = investments
    technologies.infra.stocks.evolution[:, iP] = tech_stock_infra
    technologies.infra.investments[:, iP] = investments_infra

    return activities, technologies